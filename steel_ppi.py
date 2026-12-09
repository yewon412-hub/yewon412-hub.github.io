import os
import re
import requests
from datetime import date, datetime, timedelta, timezone

# 한국은행 ECOS 인증키 (GitHub Secrets의 ECOS_KEY)
KEY = os.environ["ECOS_KEY"]
BASE = "https://ecos.bok.or.kr/api"
MONTHS = 24  # 최근 몇 개월을 보여줄지

# 보여줄 품목: 표시 이름 -> ECOS 품목명 후보 (위에 있는 이름일수록 우선)
TARGETS = {
    "열연":      ["열연강판", "열연강대", "열간압연강대", "열연"],
    "냉연":      ["냉연강판", "냉간압연강재", "냉연강대", "냉간압연강대", "냉연"],
    "후판":      ["중후판", "후판"],
    "철근·봉강": ["철근및봉강", "철근"],
    "형강":      ["형강"],
}

# (제목, 통계표 코드, 뒤에 붙일 코드) — 수출물가는 원화 기준(W)
TABLES = [
    ("생산자물가지수 (국내 판매가격)", "404Y014", ""),
    ("수출물가지수 (원화 기준, 수출 판매가격)", "402Y014", "/W"),
]

end = date.today().replace(day=1) - timedelta(days=1)
y, m = end.year, end.month - (MONTHS - 1)
while m <= 0:
    y, m = y - 1, m + 12
START, END = f"{y}{m:02d}", f"{end.year}{end.month:02d}"


def get(path):
    r = requests.get(f"{BASE}/{path}", timeout=60)
    data = r.json()
    if "RESULT" in data:  # ECOS 오류·데이터 없음
        print("ECOS 응답:", data["RESULT"])
        return []
    return next(iter(data.values())).get("row", [])


def clean(s):
    return re.sub(r"[\s·ㆍ()]", "", s or "")


def load(stat, tail):
    """통계표 하나에서 TARGETS 품목을 찾아 월별 지수를 가져와요"""
    items = [r for r in get(f"StatisticItemList/{KEY}/json/kr/1/5000/{stat}") if r.get("CYCLE") == "M"]
    print(f"\n=== {stat}: 월별 품목 {len(items)}개")
    found = {}
    for label, names in TARGETS.items():
        hit = None
        for n in names:  # 1순위: 이름이 정확히 같은 것
            hit = next((r for r in items if clean(r["ITEM_NAME"]) == clean(n)), None)
            if hit:
                break
        if not hit:
            for n in names:  # 2순위: 이름에 포함된 것
                hit = next((r for r in items if clean(n) in clean(r["ITEM_NAME"])), None)
                if hit:
                    break
        if hit:
            found[label] = (hit["ITEM_CODE"], hit["ITEM_NAME"])
            print(f"[{label}] → {hit['ITEM_NAME']} ({hit['ITEM_CODE']})")
        else:
            print(f"[{label}] 품목을 못 찾았어요. 후보:",
                  [r["ITEM_NAME"] for r in items if any(c in r["ITEM_NAME"] for c in ("강", "철", "판"))][:60])

    series = {}
    for label, (code, name) in found.items():
        rows = get(f"StatisticSearch/{KEY}/json/kr/1/1000/{stat}/M/{START}/{END}/{code}{tail}")
        if not rows and tail:  # 통화 구분 코드 없이 다시 시도
            rows = get(f"StatisticSearch/{KEY}/json/kr/1/1000/{stat}/M/{START}/{END}/{code}")
        series[label] = {r["TIME"]: float(r["DATA_VALUE"]) for r in rows if r.get("DATA_VALUE")}
    return found, series


def fmt_m(t):
    return f"{t[:4]}.{t[4:]}"


def table_html(title, stat, found, series):
    labels = [l for l in TARGETS if l in series]
    months = sorted({t for s in series.values() for t in s}, reverse=True)
    if not months:
        return f'<h2>{title}</h2><p class="note">데이터를 가져오지 못했어요 ({stat}).</p>'

    def yoy(label):
        s, t = series[label], months[0]
        prev = f"{int(t[:4]) - 1}{t[4:]}"
        if t in s and s.get(prev):
            p = (s[t] / s[prev] - 1) * 100
            color = "#2f7d4f" if p >= 0 else "#c0392b"
            return f'<span style="color:{color}">{p:+.1f}%</span>'
        return "-"

    head = "".join(f"<th>{l}</th>" for l in labels)
    yoy_row = "".join(f"<td>{yoy(l)}</td>" for l in labels)
    body = "".join(
        "<tr><td>" + fmt_m(t) + "</td>" +
        "".join(f"<td>{series[l][t]:,.1f}</td>" if t in series[l] else "<td>-</td>" for l in labels) +
        "</tr>" for t in months)
    names_note = ", ".join(f"{l}={found[l][1]}" for l in labels)
    return f"""
  <h2>{title}</h2>
  <div class="wrap"><table>
    <tr><th>월</th>{head}</tr>
    <tr class="yoy"><td>전년동월비 ({fmt_m(months[0])})</td>{yoy_row}</tr>
    {body}
  </table></div>
  <p class="note">지수 (2020=100) · 출처: 한국은행 ECOS ({stat}) · 품목: {names_note}</p>"""


sections = ""
for title, stat, tail in TABLES:
    found, series = load(stat, tail)
    sections += table_html(title, stat, found, series)

now_kst = datetime.now(timezone(timedelta(hours=9)))

html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>철강 가격지수</title>
<style>
  body {{ font-family: "Malgun Gothic", sans-serif; background:#f4f1ec; color:#333;
         max-width:1000px; margin:40px auto; padding:0 20px; }}
  h1 {{ color:#2f5d50; }}
  h2 {{ color:#2f5d50; margin-top:40px; }}
  .wrap {{ overflow-x:auto; }}
  table {{ border-collapse:collapse; width:100%; background:white; border-radius:12px;
          overflow:hidden; box-shadow:0 2px 8px rgba(0,0,0,0.08); }}
  th, td {{ padding:10px 12px; text-align:right; border-bottom:1px solid #eee; white-space:nowrap; }}
  th {{ background:#2f5d50; color:white; }}
  td:first-child, th:first-child {{ text-align:left; }}
  tr.yoy td {{ background:#f7f5f0; font-weight:bold; }}
  .note {{ font-size:13px; color:#777; margin-top:12px; }}
</style></head>
<body>
  <h1>철강 가격지수</h1>
  <p class="note">국내 판매가격(생산자물가)과 수출 판매가격(수출물가)의 흐름 · 업데이트: {now_kst:%Y-%m-%d %H:%M} (KST)</p>
  {sections}
  <p style="margin-top:32px;"><a href="steel.html">📊 철강 수입단가 · 스프레드</a> ·
  <a href="steel_supply.html">🏭 철강 수급</a> · <a href="index.html">← 홈으로</a></p>
</body></html>"""

with open("steel_ppi.html", "w", encoding="utf-8") as f:
    f.write(html)
print("steel_ppi.html 저장 완료!")
