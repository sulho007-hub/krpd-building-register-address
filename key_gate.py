"""API 키 게이트: 해시 저장, 월 한도, 분당 속도 제한.

규칙 (v2 보완판 2장):
- Authorization: Bearer <key> 또는 x-api-key 헤더
- 무료 키 월 1,000콜 (환경변수 KRPD_MONTHLY_QUOTA 로 조정, 시험용)
- 무키/잘못된 키 401, 한도 초과 429
- 키당 분당 60콜, IP당 분당 120콜 (환경변수로 조정)
- 키는 해시만 저장, 로그에 주소 원문 기록 안 함
"""
import hashlib
import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


class KeyGate:
    def __init__(self, store_path=None):
        self.store_path = store_path or os.environ.get("KRPD_KEY_STORE", "keys.json")
        self.monthly_quota = int(os.environ.get("KRPD_MONTHLY_QUOTA", "1000"))
        self.per_key_per_min = int(os.environ.get("KRPD_PER_KEY_PER_MIN", "60"))
        self.per_ip_per_min = int(os.environ.get("KRPD_PER_IP_PER_MIN", "120"))
        self._lock = threading.Lock()
        self._minute = defaultdict(deque)  # id -> timestamps
        self._keys = self._load()

    def _load(self):
        if os.path.exists(self.store_path):
            with open(self.store_path, encoding="utf-8") as f:
                return json.load(f)
        return {}

    def _save(self):
        tmp = self.store_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._keys, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.store_path)

    PLANS = {"free": 1000, "pro": 20000, "team": 100000}

    def issue_key(self, email, plan="free"):
        """이메일 1개당 1키. 원문은 발급 시 1회만 반환."""
        with self._lock:
            for h, rec in self._keys.items():
                if rec["email"] == email:
                    return None  # 이미 발급됨 (원문 재표시 불가)
            key = "krpd_" + secrets.token_urlsafe(32)
            self._keys[_hash(key)] = {
                "email": email,
                "plan": plan if plan in self.PLANS else "free",
                "created": datetime.now(timezone.utc).isoformat(),
                "usage": {},  # "YYYY-MM": count
            }
            self._save()
            return key

    def _rate_ok(self, ident, limit, now):
        q = self._minute[ident]
        while q and now - q[0] >= 60:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True

    def check(self, presented_key, ip):
        """(status, info) 반환. status 200/401/429."""
        now = time.time()
        if not presented_key:
            return 401, {"error": "api_key_required"}
        h = _hash(presented_key)
        with self._lock:
            rec = self._keys.get(h)
            if rec is None:
                return 401, {"error": "invalid_api_key"}
            if not self._rate_ok("ip:" + ip, self.per_ip_per_min, now):
                return 429, {"error": "ip_rate_limited", "retry_after_sec": 60}
            if not self._rate_ok("key:" + h, self.per_key_per_min, now):
                return 429, {"error": "key_rate_limited", "retry_after_sec": 60}
            month = datetime.now(timezone.utc).strftime("%Y-%m")
            used = rec["usage"].get(month, 0)
            quota = self.PLANS.get(rec.get("plan", "free"), self.monthly_quota)
            if os.environ.get("KRPD_MONTHLY_QUOTA"):
                quota = self.monthly_quota
            if used >= quota:
                return 429, {
                    "error": "monthly_quota_exceeded",
                    "used": used,
                    "quota": quota,
                    "remaining": 0,
                    "reset": month + "-next-month-01",
                }
            rec["usage"][month] = used + 1
            self._save()
            return 200, {"used": used + 1, "quota": quota, "plan": rec.get("plan", "free"),
                         "remaining": quota - used - 1}
