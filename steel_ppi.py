import os
import re
import requests
from datetime import date, datetime, timedelta, timezone

# 한국은행 ECOS 인증키 (GitHub Secrets의 ECOS_KEY)
KEY = os.environ["ECOS_KEY"]
BASE = "https://ecos.bok.or.kr/api"
STAT = "404Y014"   # 생산자물가지수(기본분류)
MONTHS = 24        # 최근 몇 개월을 보여줄지

# 보여줄 품목: 이름 -> ECOS 품목명 후보 (위에 있는 이름일수록 우선)
TARGETS = {
    "열연":     ["열연강대", "열간압연강대", "열연강판", "열연"],
    "냉연":     ["냉연강대", "냉간압연강대", "냉연강판", "냉연"],
    "후판":     ["중후판", "후판"],
    "철근":     ["철근"],
    "H형강":    ["H형강", "형강"],
}
SCRAP_WORDS = ["철스크랩", "철강스크랩", "고철", "철설"]  # 철스크랩 품목 이름 후보
IMPORT_STAT = "401Y015"  # 수입물가지수(원화 기준) - 생산자물가에 철스크랩이 없을 때 사용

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


# 1) 통계표 안의 품목 목록에서 이름으로 코드 찾기
items = [r for r in get(f"StatisticItemList/{KEY}/json/kr/1/5000/{STAT}") if r.get("CYCLE") == "M"]
print(f"404Y014 월별 품목 {len(items)}개")


def clean(s):
    return re.sub(r"[\s·ㆍ()]", "", s or "")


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
              [r["ITEM_NAME"] for r in items if any(c in r["ITEM_NAME"] for c in ("강", "철", "판"))][:40])

# 1-2) 철스크랩 찾기: 생산자물가지수 → 없으면 수입물가지수(원화)
def find_scrap(rows):
    for w in SCRAP_WORDS:
        hit = next((r for r in rows if clean(w) in clean(r["ITEM_NAME"])), None)
        if hit:
            return hit
    return None


print("이름에 '스크랩/고철'이 들어간 생산자물가 품목:",
      [r["ITEM_NAME"] for r in items if "스크랩" in r["ITEM_NAME"] or "고철" in r["ITEM_NAME"]])
scrap = find_scrap(items)
scrap_src = "생산자물가지수"
scrap_stat, scrap_tail = STAT, ""
if not scrap:
    imp = [r for r in get(f"StatisticItemList/{KEY}/json/kr/1/5000/{IMPORT_STAT}") if r.get("CYCLE") == "M"]
    print("이름에 '스크랩/고철'이 들어간 수입물가 품목:",
          [r["ITEM_NAME"] for r in imp if "스크랩" in r["ITEM_NAME"] or "고철" in r["ITEM_NAME"]])
    scrap = find_scrap(imp)
    scrap_src, scrap_stat, scrap_tail = "수입물가지수(원화)", IMPORT_STAT, "/W"
if scrap:
    found["철스크랩"] = (scrap["ITEM_CODE"], scrap["ITEM_NAME"])
    print(f"[철스크랩] → {scrap['ITEM_NAME']} ({scrap['ITEM_CODE']}, {scrap_src})")
else:
    print("[철스크랩] 생산자물가·수입물가 어디에서도 못 찾았어요.")

# 2) 품목별 월별 지수 가져오기
series = {}
for label, (code, name) in found.items():
    if label == "철스크랩":
        rows = get(f"StatisticSearch/{KEY}/json/kr/1/1000/{scrap_stat}/M/{START}/{END}/{code}{scrap_tail}")
        if not rows and scrap_tail:  # 원화 구분 코드 없이 다시 시도
            rows = get(f"StatisticSearch/{KEY}/json/kr/1/1000/{scrap_stat}/M/{START}/{END}/{code}")
    else:
        rows = get(f"StatisticSearch/{KEY}/json/kr/1/1000/{STAT}/M/{START}/{END}/{code}")
    series[label] = {r["TIME"]: float(r["DATA_VALUE"]) for r in rows if r.get("DATA_VALUE")}

# 2-2) 전기로 스프레드 지표 = 철근 지수 ÷ 철스크랩 지수 × 100
if series.get("철근") and series.get("철스크랩"):
    rb, sc = series["철근"], series["철스크랩"]
    series["전기로 스프레드 지표"] = {t: rb[t] / sc[t] * 100 for t in rb if sc.get(t)}

labels = list(series)
months = sorted({t for s in series.values() for t in s}, reverse=True)


def fmt_m(t):
    return f"{t[:4]}.{t[4:]}"


def yoy(label):
    s = series[label]
    if not months:
        return "-"
    t = months[0]
    prev = f"{int(t[:4]) - 1}{t[4:]}"
    if t in s and s.get(prev):
        p = (s[t] / s[prev] - 1) * 100
        color = "#2f7d4f" if p >= 0 else "#c0392b"
        return f'<span style="color:{color}">{p:+.1f}%</span>'
    return "-"


head = "".join(f'<th style="background:#a0522d">{l}</th>' if l == "전기로 스프레드 지표" else f"<th>{l}</th>" for l in labels)
yoy_row = "".join(f"<td>{yoy(l)}</td>" for l in labels)
body = "".join(
    "<tr><td>" + fmt_m(t) + "</td>" +
    "".join(f"<td>{series[l][t]:,.1f}</td>" if t in series[l] else "<td>-</td>" for l in labels) +
    "</tr>"
    for t in months)
names_note = ", ".join(f"{l}={found[l][1]}" + (f"({scrap_src})" if l == "철스크랩" else "") for l in labels if l in found)
now_kst = datetime.now(timezone(timedelta(hours=9)))

html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>국내 철강 생산자물가지수</title>
<style>
  body {{ font-family: "Malgun Gothic", sans-serif; background:#f4f1ec; color:#333;
         max-width:1000px; margin:40px auto; padding:0 20px; }}
  h1 {{ color:#2f5d50; }}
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
  <h1>국내 철강 생산자물가지수</h1>
  <div class="wrap"><table>
    <tr><th>월</th>{head}</tr>
    <tr class="yoy"><td>전년동월비 ({fmt_m(months[0]) if months else '-'})</td>{yoy_row}</tr>
    {body}
  </table></div>
  <p class="note">지수 (2020=100) · 출처: 한국은행 경제통계시스템(ECOS) 생산자물가지수(404Y014) ·
  품목: {names_note} · 전기로 스프레드 지표 = 철근 지수 ÷ 철스크랩 지수 × 100 (오르면 철근값이 스크랩값보다 더 오름 = 마진 개선) · 업데이트: {now_kst:%Y-%m-%d %H:%M} (KST)</p>
  <p><a href="steel.html">📊 철강 수입단가 · 스프레드 보기</a> · <a href="index.html">← 홈으로</a></p>
</body></html>"""

with open("steel_ppi.html", "w", encoding="utf-8") as f:
    f.write(html)
print("steel_ppi.html 저장 완료!")
