"""
한국관광 데이터랩 - 외국인 의료관광 월간 소비 리포트
출처: https://datalab.visitkorea.or.kr/datalab/portal/theme/getMedicalTourSearch.do
      (신한카드 해외 발급 카드 결제 기준 / 데이터랩 페이지 내부 엔드포인트 사용)

사용법:
    pip install requests
    python medical_tour.py            # 최신월 자동
    python medical_tour.py 202611     # 특정 월

출력:
    - 화면에 텔레그램용 리포트 텍스트
    - data/medical_tour.json  (최근 14개월 원자료 + 리포트 수치, 홈페이지용)
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import requests

KST = timezone(timedelta(hours=9))  # GitHub 서버는 UTC라 한국 시간으로 고정

URL = "https://datalab.visitkorea.or.kr/visualize/getTempleteData.do"
HEADERS = {
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://datalab.visitkorea.or.kr/datalab/portal/theme/getMedicalTourSearch.do",
}

# 리포트에 보여줄 진료과목 / 국가 (엑셀 추적 항목 기준)
DEPTS = ["피부과", "성형외과", "약국", "대학/종합병원"]
FOCUS_NATS = {"156": "중국", "392": "일본", "840": "미국",
              "158": "대만", "702": "싱가포르", "344": "홍콩"}
# 순위 집계용 전체 국가 코드 (데이터랩 국가 목록, 999=기타 제외)
ALL_NATS = {
    "158": "대만", "276": "독일", "643": "러시아", "458": "말레이시아", "484": "멕시코",
    "496": "몽골", "840": "미국", "704": "베트남", "682": "사우디아라비아", "702": "싱가포르",
    "784": "아랍에미리트", "826": "영국", "356": "인도", "360": "인도네시아", "392": "일본",
    "156": "중국", "398": "카자흐스탄", "124": "캐나다", "764": "태국", "792": "튀르키예",
    "250": "프랑스", "608": "필리핀", "036": "호주", "344": "홍콩",
}
FLAGS = {"중국": "🇨🇳", "일본": "🇯🇵", "미국": "🇺🇸", "대만": "🇹🇼", "싱가포르": "🇸🇬",
         "홍콩": "🇭🇰", "태국": "🇹🇭", "베트남": "🇻🇳", "몽골": "🇲🇳", "러시아": "🇷🇺",
         "카자흐스탄": "🇰🇿", "캐나다": "🇨🇦", "호주": "🇦🇺", "필리핀": "🇵🇭",
         "인도네시아": "🇮🇩", "말레이시아": "🇲🇾", "영국": "🇬🇧", "프랑스": "🇫🇷",
         "독일": "🇩🇪", "아랍에미리트": "🇦🇪", "사우디아라비아": "🇸🇦", "인도": "🇮🇳",
         "튀르키예": "🇹🇷", "멕시코": "🇲🇽"}


# ───────────────────────── 데이터 수집 ─────────────────────────
def fetch(qid, ym1, ym2, tab="2", nat="000"):
    data = {"qid": qid, "SGG_CD": "", "SGG_NM": "", "NAT_CD": nat,
            "BASE_YM1": ym1, "BASE_YM2": ym2, "srchAreaDate": "1", "tabDiv": tab}
    for attempt in range(3):
        try:
            r = requests.post(URL, data=data, headers=HEADERS, timeout=30)
            r.raise_for_status()
            return r.json().get("list", [])
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2)


def add_months(ym, n):
    y, m = int(ym[:4]), int(ym[4:])
    t = y * 12 + (m - 1) + n
    return f"{t // 12}{t % 12 + 1:02d}"


def collect(target_ym=None):
    end = target_ym or datetime.now(KST).strftime("%Y%m")
    start = add_months(end, -13)

    # 전체 (천원 / 건)
    tot_amt = {x["BASE_YM"]: x["CARD_COMPT_AMT"] * 1000
               for x in fetch("BY_TH_MEDIC_002_001_AMT", start, end)}
    tot_cnt = {x["BASE_YM"]: x["CARD_COMPT_CNT"]
               for x in fetch("BY_TH_MEDIC_002_001_CNT", start, end)}
    if not tot_amt:
        raise RuntimeError("데이터를 받지 못했습니다.")
    ym = target_ym or max(tot_amt)
    # 연초 누적(YTD) 비교를 위해 전년 1월부터 확보
    long_start = min(add_months(ym, -13), f"{int(ym[:4]) - 1}01")
    if long_start < start:
        tot_amt.update({x["BASE_YM"]: x["CARD_COMPT_AMT"] * 1000
                        for x in fetch("BY_TH_MEDIC_002_001_AMT", long_start, ym)})
        tot_cnt.update({x["BASE_YM"]: x["CARD_COMPT_CNT"]
                        for x in fetch("BY_TH_MEDIC_002_001_CNT", long_start, ym)})
    start = add_months(ym, -13)

    # 진료과목별 (원)
    dept_amt, dept_cnt = {}, {}
    for x in fetch("BY_TH_MEDIC_002_002_AMT", start, ym):
        dept_amt.setdefault(x["KTO_CATE_SCLS_NM"], {})[x["BASE_YM"]] = x["CARD_COMPT_AMT"]
    for x in fetch("BY_TH_MEDIC_002_002_CNT", start, ym):
        dept_cnt.setdefault(x["KTO_CATE_SCLS_NM"], {})[x["BASE_YM"]] = x["CARD_COMPT_CNT"]

    # 국가별 소비액 (천원 -> 원)
    nat_amt = {}
    for cd, nm in ALL_NATS.items():
        rows = fetch("BY_TH_MEDIC_003_003_AMT", start, ym, tab="3", nat=cd)
        nat_amt[nm] = {x["BASE_YM"]: x["CARD_COMPT_AMT_TOT"] * 1000 for x in rows}
        time.sleep(0.2)

    # 주요국 진료과목 비중 (해당월)
    nat_dept = {}
    for cd, nm in FOCUS_NATS.items():
        rows = fetch("BY_TH_MEDIC_003_001_AMT", ym, ym, tab="3", nat=cd)
        nat_dept[nm] = {x["KTO_CATE_SCLS_NM"]: x["RATE_AMT"] for x in rows}
        time.sleep(0.2)

    return {"base_ym": ym, "total_amt": tot_amt, "total_cnt": tot_cnt,
            "dept_amt": dept_amt, "dept_cnt": dept_cnt,
            "nat_amt": nat_amt, "nat_dept": nat_dept}


# ───────────────────────── 계산 / 포맷 ─────────────────────────
def growth(series, ym, lag):
    cur, prev = series.get(ym), series.get(add_months(ym, -lag))
    return (cur / prev - 1) * 100 if cur and prev else None


def arrow(p):
    if p is None:
        return "-"
    return f"{'▲' if p >= 0 else '▼'}{abs(p):.1f}%"


def won(v):
    """원 -> '2,400억' / '1.2조' 형태"""
    eok = v / 1e8
    if eok >= 10000:
        return f"{eok / 10000:.2f}조"
    if eok >= 100:
        return f"{eok:,.0f}억"
    return f"{eok:,.1f}억"


def count(v):
    return f"{v / 10000:.1f}만" if v >= 10000 else f"{v:,.0f}"


def build(d):
    ym = d["base_ym"]
    y, m = ym[:4], int(ym[4:])
    ta, tc = d["total_amt"], d["total_cnt"]

    per = {k: ta[k] / tc[k] for k in ta if tc.get(k)}  # 건당 결제액
    # 연초 누적 (YTD)
    ytd = [f"{y}{i:02d}" for i in range(1, m + 1)]
    ytd_prev = [add_months(k, -12) for k in ytd]
    ytd_cur = sum(ta.get(k, 0) for k in ytd)
    ytd_old = sum(ta.get(k, 0) for k in ytd_prev)  # 14개월 범위 밖이면 0

    L = []
    L.append(f"🏥 외국인 의료관광 소비 리포트 | {y}년 {m}월")
    L.append("")
    L.append("📊 전체")
    L.append(f"• 소비액   {won(ta[ym])}원  (YoY {arrow(growth(ta, ym, 12))} · MoM {arrow(growth(ta, ym, 1))})")
    L.append(f"• 소비건수 {count(tc[ym])}건  (YoY {arrow(growth(tc, ym, 12))} · MoM {arrow(growth(tc, ym, 1))})")
    L.append(f"• 건당 결제 {per[ym] / 1e4:,.1f}만원  (YoY {arrow(growth(per, ym, 12))})")
    if ytd_old:
        L.append(f"• 1~{m}월 누적 {won(ytd_cur)}원  (YoY {arrow((ytd_cur / ytd_old - 1) * 100)})")

    L.append("")
    L.append("💉 진료과목별 소비액  [비중 · YoY]")
    for dep in DEPTS:
        s = d["dept_amt"].get(dep, {})
        if ym not in s:
            continue
        share = s[ym] / ta[ym] * 100
        L.append(f"• {dep}  {won(s[ym])}원  [{share:.1f}% · {arrow(growth(s, ym, 12))}]")
    skin_cnt = d["dept_cnt"].get("피부과", {})
    if ym in skin_cnt:
        L.append(f"  └ 피부과 건수 {count(skin_cnt[ym])}건 (전체의 {skin_cnt[ym] / tc[ym] * 100:.1f}%, "
                 f"YoY {arrow(growth(skin_cnt, ym, 12))})")

    # 비중 변화 (전년 동월 대비 %p)
    prev = add_months(ym, -12)
    if prev in ta:
        moves = []
        for dep in DEPTS:
            s = d["dept_amt"].get(dep, {})
            if ym in s and prev in s:
                diff = round(s[ym] / ta[ym] * 100 - s[prev] / ta[prev] * 100, 1) + 0.0
                moves.append(f"{dep} {diff:+.1f}%p")
        if moves:
            L.append(f"  └ 비중 변화(YoY): {', '.join(moves)}")

    L.append("")
    L.append("🌏 국가별 소비액 TOP 7  [비중 · YoY]")
    ranked = sorted(((nm, s) for nm, s in d["nat_amt"].items() if ym in s),
                    key=lambda t: t[1][ym], reverse=True)
    for i, (nm, s) in enumerate(ranked[:7], 1):
        L.append(f"{i}. {FLAGS.get(nm, '')} {nm}  {won(s[ym])}원  "
                 f"[{s[ym] / ta[ym] * 100:.1f}% · {arrow(growth(s, ym, 12))}]")
    movers = [(nm, growth(s, ym, 12)) for nm, s in ranked[:15]]
    movers = [t for t in movers if t[1] is not None]
    if movers:
        best = max(movers, key=lambda t: t[1])
        L.append(f"  └ 상위 15개국 중 최고 성장: {FLAGS.get(best[0], '')} {best[0]} {arrow(best[1])}")

    L.append("")
    L.append("💆 주요국 피부과 · 성형외과 비중")
    for nm in FOCUS_NATS.values():
        r = d["nat_dept"].get(nm, {})
        if r:
            L.append(f"• {FLAGS.get(nm, '')} {nm}  피부과 {r.get('피부과', 0):.1f}% · "
                     f"성형외과 {r.get('성형외과', 0):.1f}%")

    L.append("")
    L.append("출처: 한국관광 데이터랩 (신한카드 해외카드 결제)")
    return "\n".join(L)


def save_json(d, text, path="data/medical_tour.json"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    out = dict(d)
    out["report"] = text
    out["updated_at"] = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else None
    data = collect(target)
    report = build(data)
    print(report)
    save_json(data, report)
