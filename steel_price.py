import os
import time
import requests
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

# 인증키는 코드에 쓰지 않고 GitHub 비밀 저장소(Secrets)에서 읽어와요
API_KEY = os.environ["API_KEY"]
URL = "https://apis.data.go.kr/1220000/nitemtrade/getNitemtradeList"
COUNTRY = ""  # 전체 국가. 중국만 보려면 "CN", 일본만 보려면 "JP"

# 조회 기간: 지난달까지 최근 12개월 (자동 계산)
last = date.today().replace(day=1) - timedelta(days=1)
y, m = last.year, last.month - 11
if m <= 0:
    y, m = y - 1, m + 12
START, END = f"{y}{m:02d}", f"{last.year}{last.month:02d}"

ITEMS = {
    "열연":     ["720810", "720825", "720826", "720827", "720836", "720837", "720838", "720839"],
    "후판":     ["720851", "720852"],
    "냉연":     ["7209"],
    "철근":     ["721420"],
    "H형강":    ["721633"],
    "철스크랩": ["720441", "720449"],
    "철광석":   ["260111", "260112"],
    "원료탄":   ["2701121000"],
}


def fetch(codes):
    """여러 HS코드의 월별 수입금액·중량을 합산해서 톤당 달러 단가로 반환"""
    total = {}
    for hs in codes:
        params = {"serviceKey": API_KEY, "strtYymm": START, "endYymm": END, "hsSgn": hs}
        if COUNTRY:
            params["cntyCd"] = COUNTRY
        r = None
        for attempt in range(1, 5):  # 관세청 서버가 느리거나 연결이 끊기면 다시 시도
            try:
                r = requests.get(URL, params=params, timeout=90)
                break
            except Exception as ex:
                print(f"  재시도 {attempt}/4 ({hs}): {ex}")
                time.sleep(5 * attempt)
        if r is None:
            print(f"[{hs}] 최종 실패 - 이 코드는 건너뛰어요")
            continue
        rows = list(ET.fromstring(r.content).iter("item"))
        if not rows:
            print(f"[{hs}] 데이터 없음. 응답 내용:", r.text[:300])
        for it in rows:
            ym = it.findtext("year") or ""
            if "총계" in ym or not ym:
                continue
            dlr = float((it.findtext("impDlr") or "0").replace(",", ""))
            wgt = float((it.findtext("impWgt") or "0").replace(",", ""))
            d, w = total.get(ym, (0, 0))
            total[ym] = (d + dlr, w + wgt)
    return {ym: d / w * 1000 for ym, (d, w) in total.items() if w > 0}


prices = {name: fetch(codes) for name, codes in ITEMS.items()}
months = sorted({mo for p in prices.values() for mo in p})
names = list(ITEMS) + ["고로스프레드", "전기로스프레드"]

table = []
for mo in months:
    g = lambda k: prices[k].get(mo)
    row = [g(k) for k in ITEMS]
    hr, ore, coal, rebar, scrap = g("열연"), g("철광석"), g("원료탄"), g("철근"), g("철스크랩")
    row.append(hr - (ore * 1.6 + coal * 0.8) if None not in (hr, ore, coal) else None)
    row.append(rebar - scrap * 1.1 if None not in (rebar, scrap) else None)
    table.append((mo, row))
    print(mo, ["-" if v is None else round(v) for v in row])

head = "".join(f"<th>{n}</th>" for n in names)
body = ""
for mo, row in reversed(table):  # 최신 월이 위로
    cells = "".join(f"<td>{v:,.0f}</td>" if v is not None else "<td>-</td>" for v in row)
    body += f"<tr><td>{mo}</td>{cells}</tr>"

now_kst = datetime.now(timezone(timedelta(hours=9)))

html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>철강 가격 모니터</title>
<style>
  body {{ font-family: "Malgun Gothic", sans-serif; background:#f4f1ec; color:#333;
         max-width:1100px; margin:40px auto; padding:0 20px; }}
  h1 {{ color:#2f5d50; }}
  table {{ border-collapse:collapse; width:100%; background:white; border-radius:12px;
          overflow:hidden; box-shadow:0 2px 8px rgba(0,0,0,0.08); }}
  th, td {{ padding:10px 12px; text-align:right; border-bottom:1px solid #eee; }}
  th {{ background:#2f5d50; color:white; }}
  td:first-child, th:first-child {{ text-align:left; }}
  th:nth-last-child(-n+2) {{ background:#a0522d; }}
  .note {{ font-size:13px; color:#777; margin-top:12px; }}
</style></head>
<body>
  <h1>철강 수입단가 · 스프레드</h1>
  <table><tr><th>월</th>{head}</tr>{body}</table>
  <p class="note">단위: US$/톤 (수입 CIF 기준) · 출처: 관세청 수출입무역통계 ·
  고로스프레드 = 열연 − (철광석×1.6 + 원료탄×0.8), 전기로스프레드 = 철근 − 철스크랩×1.1 ·
  업데이트: {now_kst:%Y-%m-%d %H:%M} (KST)</p>
  <p><a href="index.html">← 홈으로</a></p>
</body></html>"""

with open("steel.html", "w", encoding="utf-8") as f:
    f.write(html)
print("steel.html 저장 완료!")
