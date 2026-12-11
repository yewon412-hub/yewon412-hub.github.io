import os
import re
import csv
import time
import requests
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

# 관세청 시군구별 품목별 수출입실적 (인증키는 GitHub Secrets의 API_KEY)
API_KEY = os.environ["API_KEY"]
URL = "https://apis.data.go.kr/1220000/sigunguperprlstperacrs/getSigunguPerPrlstPerAcrs"
MONTHS = 24

# (품목, HS 6단위, 시도코드, 시군구 이름에 들어가는 글자, 표시 지역, 회사)
SERIES = [
    ("톡신",     "300249", "51", "춘천", "강원 춘천시", "휴젤"),
    ("톡신",     "300249", "41", "화성", "경기 화성시", "대웅제약"),
    ("톡신",     "300249", "43", "청주", "충북 청주시", "메디톡스"),
    ("톡신",     "300249", "41", "성남", "경기 성남시", "휴메딕스"),
    ("필러",     "330499", "51", "춘천", "강원 춘천시", "휴젤"),
    ("필러",     "330499", "51", "강릉", "강원 강릉시", "파마리서치"),
    ("미용기기", "901890", "11", "강남", "서울 강남구", "클래시스"),
]
AMT_UNIT = 1000  # 이 API는 수출금액을 천 달러 단위로 줘서 달러로 바꿔요
BENCHMARK = "region_benchmark.csv"   # 10단위 HS로 조회한 기준 데이터 (2024.01~)

# 최근 24개월
last = date.today().replace(day=1) - timedelta(days=1)
months = []
y, m = last.year, last.month
for _ in range(MONTHS):
    months.append(f"{y}{m:02d}")
    y, m = (y - 1, 12) if m == 1 else (y, m - 1)
months.reverse()

FAILED = []
shown_fields = False


def num(t):
    try:
        return float((t or "0").replace(",", "") or 0)
    except ValueError:
        return 0.0


def fetch(hs, sido, ym, end=None):
    """한 시도의 시군구별 행 목록 (각 행은 {항목이름: 값}). end를 주면 기간 조회"""
    global shown_fields
    params = {"serviceKey": API_KEY, "strtYymm": ym, "endYymm": end or ym, "HsSgn": hs, "sidoCd": sido,
              "numOfRows": "10000", "pageNo": "1"}
    for attempt in range(1, 5):
        try:
            r = requests.get(URL, params=params, timeout=90)
            root = ET.fromstring(r.content)
            rows = [{c.tag: (c.text or "").strip() for c in it} for it in root.iter("item")]
            if rows and not shown_fields:
                print("응답 항목 예시:", rows[0])
                shown_fields = True
            if not rows and ym == months[-1]:
                print(f"[{hs} 시도{sido} {ym}] 데이터 없음:", r.text[:200])
            return rows
        except Exception as ex:
            print(f"  재시도 {attempt}/4 ({hs} 시도{sido} {ym}): {ex}")
            time.sleep(5 * attempt)
    FAILED.append(f"{hs} 시도{sido} {ym}")
    return []


def pick(rows, key):
    """행 목록에서 시군구 이름에 key(예: '춘천')가 들어간 행의 수출금액·중량 합계"""
    amt = wgt = 0.0
    hit = False
    for r in rows:
        name_ok = any(key in v for k, v in r.items() if not any(c.isdigit() for c in v))
        if not name_ok:
            continue
        hit = True
        for k, v in r.items():
            kl = k.lower()
            if "exp" in kl and ("dlr" in kl or "amt" in kl or "usd" in kl) and "cnt" not in kl:
                amt += num(v) * AMT_UNIT
            elif "exp" in kl and "wgt" in kl:
                wgt += num(v)
    return (amt, wgt) if hit else (0.0, 0.0)


def period_of(row):
    """행에서 'YYYY.MM' 또는 'YYYYMM' 모양의 기간 값을 찾아 YYYYMM으로"""
    for v in row.values():
        mm = re.fullmatch(r"(\d{4})[.\-/]?(\d{2})", v)
        if mm and 1 <= int(mm.group(2)) <= 12:
            return mm.group(1) + mm.group(2)
    return None


# ===== 1) 조회 (같은 품목·시도는 한 번만) =====
# 빠른 방법: 12개월을 한 번에 조회해서 월별로 나눠요. 월별로 안 나뉘어 오면 한 달씩 조회해요.
cache = {}
halves = [months[:12], months[12:]]
for item, hs, sido, key, region, co in SERIES:
    if (hs, sido, months[0]) in cache:
        continue
    for half in halves:
        rows = fetch(hs, sido, half[0], half[-1])
        by_month = {}
        for r in rows:
            p = period_of(r)
            if p:
                by_month.setdefault(p, []).append(r)
        if len(by_month) > 1 or (len(half) == 1 and by_month):
            print(f"[{hs} 시도{sido} {half[0]}~{half[-1]}] 한 번에 조회 성공 ({len(by_month)}개월)")
            for ym in half:
                cache[(hs, sido, ym)] = by_month.get(ym, [])
        else:
            print(f"[{hs} 시도{sido} {half[0]}~{half[-1]}] 월별로 안 나뉘어서 한 달씩 조회")
            for ym in half:
                cache[(hs, sido, ym)] = fetch(hs, sido, ym)

data = {}  # (품목, 지역) -> {월: (금액USD, 중량kg)}
for item, hs, sido, key, region, co in SERIES:
    data[(item, region)] = {ym: pick(cache[(hs, sido, ym)], key) for ym in months}
    tot = sum(v[0] for v in data[(item, region)].values())
    print(f"[{item} {region}] 24개월 수출 합계 ${tot:,.0f}")

# ===== 2) 10단위 기준 데이터와 비교 =====
bench = {}
if os.path.exists(BENCHMARK):
    with open(BENCHMARK, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            bench.setdefault((r["품목"], r["지역"]), {})[r["월"]] = float(r["수출금액_USD"] or 0)


def k(v):
    return f"{v / 1000:,.0f}"


check_rows, check_details = "", ""
for item, hs, sido, key, region, co in SERIES:
    b = bench.get((item, region), {})
    d = data[(item, region)]
    overlap = [ym for ym in months if ym in b and d.get(ym, (0, 0))[0] > 0]
    if not overlap:
        verdict = "비교할 달 없음"
        s10 = s6 = gap = None
    else:
        s10 = sum(b[ym] for ym in overlap)
        s6 = sum(d[ym][0] for ym in overlap)
        gap = (s6 / s10 - 1) * 100 if s10 else None
        verdict = "✅ 차이 작음" if gap is not None and abs(gap) < 5 else "⚠️ 차이 큼"
        if item == "미용기기":
            verdict += " (원래 6단위라 거의 같아야 정상)"
    check_rows += (f"<tr><td>{item}</td><td>{region} ({co})</td><td>{len(overlap)}</td>"
                   f"<td>{'-' if s10 is None else k(s10)}</td><td>{'-' if s6 is None else k(s6)}</td>"
                   f"<td>{'-' if gap is None else f'{gap:+.1f}%'}</td><td>{verdict}</td></tr>")
    if overlap:
        rows = ""
        for ym in reversed(overlap):
            a, c = b[ym], d[ym][0]
            g = (c / a - 1) * 100 if a else 0
            rows += f"<tr><td>{ym[:4]}.{ym[4:]}</td><td>{k(a)}</td><td>{k(c)}</td><td>{g:+.1f}%</td></tr>"
        check_details += (f"<details><summary>{item} · {region} 월별 비교</summary><table>"
                          f"<tr><th>월</th><th>10단위 (파일)</th><th>6단위 (API)</th><th>차이</th></tr>"
                          f"{rows}</table></details>")

# ===== 3) 지역별 월간 수출 표 =====
labels = [(item, region, co) for item, hs, sido, key, region, co in SERIES]
head = "".join(f"<th>{i}<br><small>{r.split()[-1]} · {c}</small></th>" for i, r, c in labels)


def yoy(item, region, ym):
    prev = f"{int(ym[:4]) - 1}{ym[4:]}"
    cur, old = data[(item, region)].get(ym, (0, 0))[0], data[(item, region)].get(prev, (0, 0))[0]
    if not old:
        return ""
    p = (cur / old - 1) * 100
    color = "#2f7d4f" if p >= 0 else "#c0392b"
    return f'<br><small style="color:{color}">{p:+.0f}%</small>'


body = ""
for ym in reversed(months):
    if not any(data[(i, r)].get(ym, (0, 0))[0] for i, r, c in labels):
        continue  # 아직 발표 전인 달은 건너뛰기
    body += f"<tr><td>{ym[:4]}.{ym[4:]}</td>" + "".join(
        f"<td>{k(data[(i, r)][ym][0])}{yoy(i, r, ym)}</td>" for i, r, c in labels) + "</tr>"

# CSV로도 저장
with open("region_data.csv", "w", encoding="utf-8-sig", newline="") as f:
    w = csv.writer(f)
    w.writerow(["품목", "지역", "회사", "월", "수출금액_USD", "수출중량_kg"])
    for item, hs, sido, key, region, co in SERIES:
        for ym in months:
            a, g = data[(item, region)][ym]
            w.writerow([item, region, co, ym, round(a), round(g, 1)])

warn = ""
if FAILED:
    warn = ('<p class="warn">⚠️ 관세청 조회 ' + str(len(FAILED)) + "건 실패 (해당 달 숫자가 0으로 보일 수 있어요): "
            + ", ".join(FAILED) + "</p>")
now_kst = datetime.now(timezone(timedelta(hours=9)))

html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>미용의료 지역별 수출</title>
<style>
  body {{ font-family: "Malgun Gothic", sans-serif; background:#f4f1ec; color:#333;
         max-width:1150px; margin:40px auto; padding:0 20px; }}
  h1, h2 {{ color:#2f5d50; }}
  .card {{ background:white; border-radius:12px; padding:20px; margin-bottom:24px;
          box-shadow:0 2px 8px rgba(0,0,0,0.08); overflow-x:auto; }}
  table {{ border-collapse:collapse; width:100%; margin-bottom:8px; }}
  th, td {{ padding:8px 10px; text-align:right; border-bottom:1px solid #eee; white-space:nowrap; }}
  th {{ background:#2f5d50; color:white; }}
  td:first-child, th:first-child {{ text-align:left; }}
  details {{ margin-top:6px; }} summary {{ cursor:pointer; color:#2f5d50; padding:4px 0; }}
  .note {{ font-size:13px; color:#777; }}
  .warn {{ background:#fdecea; color:#c0392b; padding:10px 14px; border-radius:8px; }}
</style></head>
<body>
  <h1>미용의료 지역별 수출 (공장 소재지 기준)</h1>
  <p class="note">출처: 관세청 시군구별 품목별 수출입실적 · 수출 지역 = 제조장소 우편번호 기준 · 신고수리일 기준 ·
  톡신 HS 300249, 필러 HS 330499, 미용기기 HS 901890 (6단위) · 업데이트: {now_kst:%Y-%m-%d %H:%M} (KST) ·
  <a href="region_data.csv">CSV 내려받기</a></p>
  {warn}

  <div class="card">
    <h2>지역별 월간 수출 (천 달러, 아래는 전년동월비)</h2>
    <table><tr><th>월</th>{head}</tr>{body}</table>
  </div>

  <div class="card">
    <h2>검증: 6단위 API vs 10단위 기준 데이터</h2>
    <p class="note">같은 지역·같은 달끼리 수출금액 합계를 비교했어요. 차이 5% 미만이면 ✅</p>
    <table><tr><th>품목</th><th>지역 (회사)</th><th>비교 개월</th><th>10단위 합계</th><th>6단위 합계</th>
    <th>차이</th><th>판정</th></tr>{check_rows}</table>
    {check_details}
  </div>

  <p><a href="beauty.html">💉 톡신 · 필러 · 미용기기 국가별 수출입</a> · <a href="index.html">← 홈으로</a></p>
</body></html>"""

with open("region.html", "w", encoding="utf-8") as f:
    f.write(html)
print("region.html, region_data.csv 저장 완료!")
