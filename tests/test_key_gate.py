"""키 게이트 시험: 무키 401 / 잘못된 키 401 / 정상 200 / 월 한도 429 / 분당 제한 429.

서버를 로컬 포트로 띄우고 실제 HTTP로 확인한다. 주소 변환은 캐시/실호출 1건만 쓴다.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

results = []


def call(port, path, key=None, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                 data=json.dumps(body or {}).encode(),
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {key}"} if key else {})},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def check(name, got, want):
    results.append({"case": name, "got": got, "want": want, "ok": got == want})
    print(("OK " if got == want else "FAIL"), name, "got", got, "want", want)


def run_server(port, env_extra):
    env = {**os.environ, "PORT": str(port), **env_extra}
    p = subprocess.Popen([sys.executable, "server.py"], cwd=ROOT, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2) as r:
                if r.status == 200:
                    return p
        except Exception:
            time.sleep(0.1)
    raise RuntimeError("server did not start")


tmp = tempfile.mkdtemp()
store = os.path.join(tmp, "keys.json")

# 1) 기본 게이트: 월 한도 3으로 줄여 한도 초과까지 시험
os.environ["KRPD_KEY_STORE"] = store
from key_gate import KeyGate
key = KeyGate(store).issue_key("test@example.com")
assert key
check("키 재발급 차단(이메일 1개당 1키)", KeyGate(store).issue_key("test@example.com"), None)
with open(store, encoding="utf-8") as f:
    check("원문 키 미저장(해시만)", key in f.read(), False)

p = run_server(18787, {"KRPD_KEY_STORE": store, "KRPD_MONTHLY_QUOTA": "3"})
try:
    s, _ = call(18787, "/mcp")
    check("무키 /mcp 차단", s, 401)
    s, _ = call(18787, "/v1/building/by-address", key="krpd_wrong")
    check("잘못된 키 차단", s, 401)
    s, b = call(18787, "/v1/building/by-address", key=key,
                body={"address": "서울특별시 종로구 청운동 1"})
    check("정상 키 + 주소 변환", s, 200)
    check("변환 코드 정확", (b.get("resolved") or {}).get("sigungu_cd"), "11110")
    for _ in range(2):
        s, _ = call(18787, "/v1/building/by-address", key=key,
                    body={"address": "서울특별시 종로구 청운동 1"})
    check("한도 내 마지막 호출", s, 200)
    s, b = call(18787, "/v1/building/by-address", key=key,
                body={"address": "서울특별시 종로구 청운동 1"})
    check("월 한도 초과", s, 429)
    check("429에 남은 콜 0 표시", b.get("remaining"), 0)
finally:
    p.terminate()

# 2) 분당 속도 제한: 키당 분당 2콜
store2 = os.path.join(tmp, "keys2.json")
key2 = KeyGate(store2).issue_key("rate@example.com")
p = run_server(18788, {"KRPD_KEY_STORE": store2, "KRPD_PER_KEY_PER_MIN": "2"})
try:
    codes = [call(18788, "/mcp", key=key2,
                  body={"address": "서울특별시 종로구 청운동 1"})[0] for _ in range(3)]
    check("분당 제한 3번째 차단", codes, [200, 200, 429])
finally:
    p.terminate()

ok = sum(r["ok"] for r in results)
out = os.path.join(os.path.dirname(__file__), "key_gate_result.json")
with open(out, "w", encoding="utf-8") as f:
    json.dump({"total": len(results), "passed": ok, "rows": results}, f,
              ensure_ascii=False, indent=2)
print(f"통과 {ok}/{len(results)}  결과: {out}")
sys.exit(0 if ok == len(results) else 1)
