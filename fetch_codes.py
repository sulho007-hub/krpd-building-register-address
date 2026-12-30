"""행정표준코드관리시스템에서 법정동코드 전체자료를 받아 data/bjd_codes.tsv.gz 갱신.

로그인 없이 공개 다운로드. 분기 1회 갱신 권장 (코드 변경은 드묾).
"""
import gzip
import os
import urllib.parse
import urllib.request
import zipfile
from io import BytesIO

URL = ("https://www.code.go.kr/etc/codeFullDown.do?cPage=1&regionCd_pk=&chkWantCnt=0"
       "&reqSggCd=&reqUmdCd=&reqRiCd=&searchOk=&codeseId="
       + urllib.parse.quote("법정동코드")
       + "&pageSize=10&regionCd=&locataddNm=&sidoCd=*&sggCd=*&umdCd=*&riCd=*"
         "&disuseAt=0&stdate=&enddate=")


def main():
    req = urllib.request.Request(URL, headers={"User-Agent": "krpd-fetch-codes/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        blob = resp.read()
    z = zipfile.ZipFile(BytesIO(blob))
    raw = z.read(z.namelist()[0]).decode("cp949")
    lines = [l for l in raw.splitlines() if l.endswith("\t존재")]
    out = os.path.join(os.path.dirname(__file__), "data", "bjd_codes.tsv.gz")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with gzip.open(out, "wt", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"{len(lines)}건 저장: {out} ({os.path.getsize(out)} bytes)")


if __name__ == "__main__":
    main()
