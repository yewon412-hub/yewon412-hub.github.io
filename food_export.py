import os
import csv
import requests
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

# 인증키는 GitHub 비밀 저장소(Secrets)의 API_KEY에서 읽어와요 (철강 가격표와 같은 키)
API_KEY = os.environ["API_KEY"]
URL = "https://apis.data.go.kr/1220000/nitemtrade/getNitemtradeList"

# 조회 기간: 지난달까지 최근 12개월 (자동 계산)
last = date.today().replace(day=1) - timedelta(days=1)
y, m = last.year, last.month - 11
if m <= 0:
    y, m = y - 1, m + 12
START, END = f"{y}{m:02d}", f"{last.year}{last.month:02d}"

COUNTRY_NAMES = {
    "": "전체", "US": "미국", "CN": "중국", "JP": "일본", "AE": "UAE",
    "HK": "홍콩", "ID": "인도네시아", "AU": "호주", "NL": "네덜란드",
    "MY": "말레이시아", "RU": "러시아",
}

# 품목과 국가 목록. 국가를 바꾸고 싶으면 countries 안의 코드만 고치면 돼요 ("" = 전체)
ITEMS = [
    {"name": "담배(궐련)",      "hs": "2402201000", "countries": ["", "AE", "JP", "HK"]},
    {"name": "담배(NGP 스틱)",  "hs": "2403199000", "countries": ["", "ID"]},
    {"name": "홍삼",            "hs": "1302191210", "countries": ["", "CN", "US"]},
    {"name": "만두",            "hs": "1902200000", "countries": ["", "US", "JP", "AU"]},
    {"name": "즉석밥",          "hs": "1904901010", "countries": ["", "US", "JP", "AU"]},
    {"name": "라면",            "hs": "1902301010", "countries": ["", "CN", "US", "NL", "JP", "ID"]},
    {"name": "라이신",          "hs": "292241",     "countries": [""]},
    {"name": "소주",            "hs": "2208904000", "countries": ["", "US", "JP"]},
    {"name": "과일소주",        "hs": "2208709000", "countries": ["", "US", "CN", "MY"]},
    {"name": "음료",            "hs": "2202101000", "countries": ["", "RU", "US"]},
    {"name": "소스",            "hs": "2103",       "countries": [""]},
    {"name": "말차",            "hs": "0902200000", "countries": [""]},
    {"name": "건기식",          "hs": "210690",     "countries": ["", "CN", "JP", "US"]},
]


def num(text):
    return float((text or "0").replace(",", "") or 0)


def fetch(hs, cnty):
    """한 품목·한 국가의 월별 [수출금액, 수출중량, (수입금액, 수입중량은 표시 안 함)]"""
    data = {}
    prev_first = None
    for page in range(1, 31):
        params = {"serviceKey": API_KEY, "strtYymm": START, "endYymm": END,
                  "hsSgn": hs, "numOfRows": "1000", "pageNo": str(page)}
        if cnty:
            params["cntyCd"] = cnty
        try:
            r = requests.get(URL, params=params, timeout=60)
            root = ET.fromstring(r.content)
        except Exception as e:
            print(f"[{hs} {cnty or '전체'}] 요청 실패: {e}")
            break
        rows = list(root.iter("item"))
        if not rows:
            if page == 1:
                print(f"[{hs} {cnty or '전체'}] 데이터 없음. 응답:", r.text[:300])
            break
        first = ET.tostring(rows[0])
        if first == prev_first:  # 같은 페이지가 반복되면 중단
            break
        prev_first = first
        for it in rows:
            ym = it.findtext("year") or ""
            if not ym or "총계" in ym:
                continue
            v = data.setdefault(ym, [0.0, 0.0, 0.0, 0.0])
            v[0] += num(it.findtext("expDlr"))
            v[1] += num(it.findtext("expWgt"))
            v[2] += num(it.findtext("impDlr"))
            v[3] += num(it.findtext("impWgt"))
        total = int(num(root.findtext(".//totalCount")))
        if total <= page * 1000:
            break
    return data


# ===== 데이터 가져오기 =====
results = []
for item in ITEMS:
    per_country = {}
    for c in item["countries"]:
        per_country[c] = fetch(item["hs"], c)
        print(f"{item['name']} / {COUNTRY_NAMES.get(c, c)}: {len(per_country[c])}개월")
    results.append((item, per_country))

# ===== CSV 저장 (엑셀로 열 수 있어요) =====
with open("food_data.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["품목", "HS코드", "국가", "월", "수출금액(USD)", "수출중량(kg)"])
    for item, per_country in results:
        for c, data in per_country.items():
            for ym in sorted(data):
                w.writerow([item["name"], item["hs"], COUNTRY_NAMES.get(c, c), ym,
                            *[round(x) for x in data[ym][:2]]])

# ===== HTML 만들기 =====
def k(v):  # 천 달러
    return f"{v / 1000:,.0f}"


def kg(v):
    return f"{v:,.0f}"


def mom(cur, prev):
    if not prev:
        return "-"
    p = (cur / prev - 1) * 100
    color = "#2f7d4f" if p >= 0 else "#c0392b"
    return f'<span style="color:{color}">{p:+.1f}%</span>'


sections = ""
for item, per_country in results:
    months = sorted({ym for d in per_country.values() for ym in d})
    if not months:
        sections += f"<div class=\"card\" id=\"{item['hs']}\"><h2>{item['name']} <small>HS {item['hs']}</small></h2><p>데이터 없음</p></div>"
        continue
    latest = months[-1]
    prev = months[-2] if len(months) > 1 else None

    summary = ""
    for c, data in per_country.items():
        cur = data.get(latest, [0, 0, 0, 0])
        before = data.get(prev, [0, 0, 0, 0]) if prev else [0, 0, 0, 0]
        cls = ' class="total"' if c == "" else ""
        summary += (f"<tr{cls}><td>{COUNTRY_NAMES.get(c, c)}</td><td>{k(cur[0])}</td>"
                    f"<td>{mom(cur[0], before[0])}</td><td>{kg(cur[1])}</td></tr>")

    details = ""
    for c, data in per_country.items():
        rows = "".join(
            f"<tr><td>{ym}</td><td>{k(data.get(ym, [0]*4)[0])}</td><td>{kg(data.get(ym, [0]*4)[1])}</td></tr>"
            for ym in reversed(months))
        details += (f"<details><summary>{COUNTRY_NAMES.get(c, c)} 월별 추이</summary>"
                    f"<table><tr><th>월</th><th>수출금액</th><th>수출중량</th></tr>"
                    f"{rows}</table></details>")

    sections += f"""
    <div class="card" id="{item['hs']}">
      <h2>{item['name']} <small>HS {item['hs']}</small></h2>
      <p class="sub">{latest} 기준 · 금액 단위 천 달러, 중량 단위 kg</p>
      <table>
        <tr><th>국가</th><th>수출금액</th><th>전월비</th><th>수출중량</th></tr>
        {summary}
      </table>
      {details}
    </div>"""

nav = "".join(f'<a href="#{it["hs"]}">{it["name"]}</a>' for it, _ in results)

now_kst = datetime.now(timezone(timedelta(hours=9)))

html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>음식료 · 담배 수출 모니터</title>
<style>
  body {{ font-family: "Malgun Gothic", sans-serif; background:#f4f1ec; color:#333;
         max-width:1000px; margin:40px auto; padding:0 20px; }}
  h1 {{ color:#2f5d50; }}
  h2 {{ margin:0 0 4px; color:#2f5d50; }}
  h2 small {{ font-size:14px; color:#999; font-weight:normal; }}
  .sub {{ margin:0 0 12px; font-size:13px; color:#777; }}
  .card {{ background:white; border-radius:12px; padding:20px; margin-bottom:24px;
          box-shadow:0 2px 8px rgba(0,0,0,0.08); overflow-x:auto; }}
  table {{ border-collapse:collapse; width:100%; margin-bottom:8px; }}
  th, td {{ padding:8px 10px; text-align:right; border-bottom:1px solid #eee; white-space:nowrap; }}
  th {{ background:#2f5d50; color:white; }}
  td:first-child, th:first-child {{ text-align:left; }}
  tr.total td {{ font-weight:bold; background:#f7f5f0; }}
  details {{ margin-top:6px; }}
  summary {{ cursor:pointer; color:#2f5d50; padding:4px 0; }}
  .nav a {{ display:inline-block; margin:0 6px 6px 0; padding:4px 10px; background:white;
          border-radius:14px; text-decoration:none; color:#2f5d50; font-size:14px; }}
  .note {{ font-size:13px; color:#777; }}
</style></head>
<body>
  <h1>음식료 · 담배 수출</h1>
  <p class="nav">{nav}</p>
  <p class="note">조회 기간 {START[:4]}.{START[4:]} ~ {END[:4]}.{END[4:]} · 출처: 관세청 수출입무역통계
  (수출 FOB, 신고수리일 기준) · 업데이트: {now_kst:%Y-%m-%d %H:%M} (KST) ·
  <a href="food_data.csv">전체 데이터 CSV 내려받기</a></p>
  {sections}
  <p><a href="index.html">← 홈으로</a></p>
</body></html>"""

with open("food.html", "w", encoding="utf-8") as f:
    f.write(html)
print("food.html, food_data.csv 저장 완료!")
