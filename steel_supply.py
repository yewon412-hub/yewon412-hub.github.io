import os
import time
import re
import requests
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone

# 인증키 (GitHub Secrets)
CUSTOMS_KEY = os.environ["API_KEY"]    # 공공데이터포털 (관세청)
KOSIS_KEY = os.environ["KOSIS_KEY"]    # KOSIS

CUSTOMS_URL = "https://apis.data.go.kr/1220000/nitemtrade/getNitemtradeList"
KOSIS_URL = "https://kosis.kr/openapi/Param/statisticsParameterData.do"
KOSIS_ORG, KOSIS_TBL = "363", "TX_36301_A000"   # 한국철강협회 철강 생산량 (월)
MONTHS = 24

# 품목: 표시 이름 -> (관세청 HS 코드들, KOSIS 품목명 후보)
PRODUCTS = {
    "열연": (["720810", "720825", "720826", "720827", "720836", "720837", "720838", "720839"],
             ["열연강판", "열연강대", "열연"]),
    "후판": (["720851", "720852"], ["후판"]),
    "냉연": (["7209"], ["냉연강판", "냉연강대", "냉연"]),
    "철근": (["721420"], ["철근"]),
    "형강": (["7216"], ["형강"]),
}

# 최근 24개월 (관세청은 한 번에 1년까지라 두 번에 나눠 조회)
last = date.today().replace(day=1) - timedelta(days=1)


def ym_shift(y, m, k):
    m += k
    while m <= 0:
        y, m = y - 1, m + 12
    return y, m


y1, m1 = ym_shift(last.year, last.month, -(MONTHS - 1))
y2, m2 = ym_shift(last.year, last.month, -(MONTHS // 2 - 1))
y3, m3 = ym_shift(last.year, last.month, -(MONTHS // 2))
PERIODS = [(f"{y1}{m1:02d}", f"{y3}{m3:02d}"), (f"{y2}{m2:02d}", f"{last.year}{last.month:02d}")]


def num(t):
    return float((t or "0").replace(",", "") or 0)


# ===== 1) 관세청: 수출·수입 물량 (톤) =====
FAILED = []  # 끝까지 실패한 조회 기록 (페이지에 경고 표시)


def fetch_customs(params):
    """관세청 서버가 느릴 때를 대비해 최대 4번까지 다시 시도"""
    for attempt in range(1, 5):
        try:
            r = requests.get(CUSTOMS_URL, params=params, timeout=90)
            return list(ET.fromstring(r.content).iter("item"))
        except Exception as ex:
            print(f"  재시도 {attempt}/4 ({params['hsSgn']} {params.get('cntyCd', '전체')} {params['strtYymm']}): {ex}")
            time.sleep(5 * attempt)
    return None


def customs(codes, cnty):
    """월별 {'YYYYMM': [수출톤, 수입톤]}"""
    out = {}
    for hs in codes:
        for s, e in PERIODS:
            params = {"serviceKey": CUSTOMS_KEY, "strtYymm": s, "endYymm": e, "hsSgn": hs}
            if cnty:
                params["cntyCd"] = cnty
            rows = fetch_customs(params)
            if rows is None:
                FAILED.append(f"{hs} {cnty or '전체'} {s}~{e}")
                print(f"[관세청 {hs} {cnty or '전체'} {s}~{e}] 최종 실패")
                continue
            for it in rows:
                ym = (it.findtext("year") or "").replace(".", "")
                if len(ym) != 6 or not ym.isdigit():
                    continue  # '총계' 같은 행 제외
                v = out.setdefault(ym, [0.0, 0.0])
                v[0] += num(it.findtext("expWgt")) / 1000
                v[1] += num(it.findtext("impWgt")) / 1000
    return out


# ===== 2) KOSIS: 생산량 (톤) =====
def kosis_rows():
    base = {"method": "getList", "apiKey": KOSIS_KEY, "orgId": KOSIS_ORG, "tblId": KOSIS_TBL,
            "itmId": "ALL", "prdSe": "M", "newEstPrdCnt": str(MONTHS + 6),
            "format": "json", "jsonVD": "Y"}
    # 분류 단계 수를 몰라서 1단계부터 차례로 시도
    for depth in (1, 2, 3):
        params = dict(base, **{f"objL{i}": "ALL" for i in range(1, depth + 1)})
        try:
            data = requests.get(KOSIS_URL, params=params, timeout=60).json()
        except Exception as ex:
            print("KOSIS 요청 실패:", ex)
            return []
        if isinstance(data, list) and data:
            return data
        print(f"KOSIS 응답(분류 {depth}단계):", data)
    return []


def clean(s):
    return re.sub(r"[\s·ㆍ()]", "", s or "")


rows = kosis_rows()
names = sorted({r.get("C1_NM", "") for r in rows})
print("KOSIS 분류 이름:", names)
print("KOSIS 항목 이름:", sorted({r.get("ITM_NM", "") for r in rows}))


def production(cands):
    """KOSIS에서 품목 이름으로 월별 생산량(톤) 찾기"""
    pick = None
    for c in cands:  # 정확히 같은 이름 → 포함된 이름 순서
        pick = next((n for n in names if clean(n) == clean(c)), None) or \
               next((n for n in names if clean(c) in clean(n)), None)
        if pick:
            break
    if not pick:
        return None, {}
    mine = [r for r in rows if r.get("C1_NM") == pick]
    c2s = {r.get("C2_NM") for r in mine if r.get("C2_NM")}
    if len(c2s) > 1:  # 2단계 분류가 있으면 합계(계·전체)만 사용
        tot = next((c for c in c2s if "계" in c or "전체" in c), None)
        if tot:
            mine = [r for r in mine if r.get("C2_NM") == tot]
        print(f"  {pick} 2단계 분류: {sorted(c2s)} → {tot or '첫 번째 값'} 사용")
    itms = sorted({r.get("ITM_NM", "") for r in mine})
    use = next((i for i in itms if "생산" in i), itms[0] if itms else "")
    out = {}
    for r in mine:
        if r.get("ITM_NM", "") != use:
            continue
        try:
            v = float(str(r.get("DT", "")).replace(",", ""))
        except ValueError:
            continue
        unit = r.get("UNIT_NM", "") or ""
        if "천" in unit:
            v *= 1000
        out.setdefault(r["PRD_DE"][:6], v)  # 같은 달에 여러 항목이면 첫 번째
    return pick, out


# ===== 3) 품목별로 모으기 =====
results = {}
for label, (codes, cands) in PRODUCTS.items():
    total = customs(codes, "")
    cn = customs(codes, "CN")
    jp = customs(codes, "JP")
    kname, prod = production(cands)
    print(f"[{label}] KOSIS → {kname or '못 찾음'} / 관세청 {len(total)}개월")
    results[label] = (kname, prod, total, cn, jp)


# ===== 4) HTML =====
def t(v):
    return "-" if v is None else f"{v / 1000:,.1f}"   # 천 톤


def fmt_m(x):
    return f"{x[:4]}.{x[4:]}"


cards = ""
for label, (kname, prod, total, cn, jp) in results.items():
    months = sorted(set(total) | set(prod), reverse=True)[:MONTHS]
    body = ""
    for mth in months:
        p = prod.get(mth)
        ex, im = total.get(mth, [None, None])
        c = cn.get(mth, [0, 0])[1]
        j = jp.get(mth, [0, 0])[1]
        share = f"{(c + j) / im * 100:.0f}%" if im else "-"
        cons = p + im - ex if None not in (p, ex, im) else None
        body += (f"<tr><td>{fmt_m(mth)}</td><td>{t(p)}</td><td>{t(ex)}</td><td>{t(im)}</td>"
                 f"<td>{t(c)}</td><td>{t(j)}</td><td>{share}</td><td class='cons'>{t(cons)}</td></tr>")
    cards += f"""
  <div class="card" id="{label}">
    <h2>{label}</h2>
    <div class="wrap"><table>
      <tr><th>월</th><th>생산</th><th>수출</th><th>수입</th><th>중국산 수입</th><th>일본산 수입</th>
          <th>중·일 비중</th><th class="cons">내수(명목소비 추정)</th></tr>
      {body}
    </table></div>
    <p class="note">생산: KOSIS 한국철강협회 '{kname or '못 찾음'}' · 수출입: 관세청 HS {', '.join(PRODUCTS[label][0])}</p>
  </div>"""

warn = ""
if FAILED:
    warn = ('<p style="background:#fdecea;color:#c0392b;padding:10px 14px;border-radius:8px;">'
            f"⚠️ 관세청 조회 {len(FAILED)}건이 실패해서 일부 수출입 숫자가 실제보다 작을 수 있어요: "
            + ", ".join(FAILED) + "</p>")

now_kst = datetime.now(timezone(timedelta(hours=9)))
nav = " ".join(f'<a href="#{l}">{l}</a>' for l in results)

html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>철강 수급</title>
<style>
  body {{ font-family: "Malgun Gothic", sans-serif; background:#f4f1ec; color:#333;
         max-width:1100px; margin:40px auto; padding:0 20px; }}
  h1 {{ color:#2f5d50; }}
  h2 {{ color:#2f5d50; margin:0 0 12px; }}
  .nav a {{ display:inline-block; margin:0 6px 6px 0; padding:4px 12px; background:white;
           border-radius:14px; text-decoration:none; color:#2f5d50; }}
  .card {{ background:white; border-radius:12px; padding:20px; margin-bottom:24px;
          box-shadow:0 2px 8px rgba(0,0,0,0.08); }}
  .wrap {{ overflow-x:auto; }}
  table {{ border-collapse:collapse; width:100%; }}
  th, td {{ padding:8px 10px; text-align:right; border-bottom:1px solid #eee; white-space:nowrap; }}
  th {{ background:#2f5d50; color:white; }}
  th.cons {{ background:#a0522d; }}
  td.cons {{ font-weight:bold; }}
  td:first-child, th:first-child {{ text-align:left; }}
  .note {{ font-size:13px; color:#777; margin-top:10px; }}
</style></head>
<body>
  <h1>철강 수급 (생산 · 수출입 · 내수)</h1>
  <p class="nav">{nav}</p>
  {warn}
  <p class="note">단위: 천 톤 · 내수(명목소비 추정) = 생산 + 수입 − 수출 ·
  생산은 철강협회 통계라 관세청보다 1~2개월 늦게 나와요(최근 달은 '-') ·
  HS 코드와 협회 품목 분류가 완전히 같지 않아 추정치예요 · 업데이트: {now_kst:%Y-%m-%d %H:%M} (KST)</p>
  {cards}
  <p><a href="steel.html">📊 철강 수입단가 · 스프레드</a> · <a href="steel_ppi.html">📈 철강 가격지수</a> ·
  <a href="index.html">← 홈으로</a></p>
</body></html>"""

with open("steel_supply.html", "w", encoding="utf-8") as f:
    f.write(html)
print("steel_supply.html 저장 완료!")
