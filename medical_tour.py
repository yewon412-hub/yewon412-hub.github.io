"""
한국관광 데이터랩 - 외국인 의료관광 월간 소비 지표 수집
출처: https://datalab.visitkorea.or.kr/datalab/portal/theme/getMedicalTourSearch.do
(공식 오픈API가 아니라 데이터랩 페이지가 내부적으로 쓰는 엔드포인트)

사용법:
    pip install requests
    python medical_tour.py            # 최신월 자동
    python medical_tour.py 202611     # 특정 월
"""
import sys
from datetime import datetime

import requests

URL = "https://datalab.visitkorea.or.kr/visualize/getTempleteData.do"
HEADERS = {
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://datalab.visitkorea.or.kr/datalab/portal/theme/getMedicalTourSearch.do",
}

# qid 목록 (데이터랩 medical_tour.js 기준)
#   BY_TH_MEDIC_002_001_AMT : 의료 소비액 합계 (단위: 천원)
#   BY_TH_MEDIC_002_001_CNT : 의료 소비건수 합계
#   BY_TH_MEDIC_002_002_AMT : 진료과목별 소비액 + 비중
#   BY_TH_MEDIC_002_002_CNT : 진료과목별 소비건수 + 비중
#   진료과목: 피부과, 성형외과, 약국, 대학/종합병원, 치과, 안과, 한의학과, 한약방


def fetch(qid, ym1, ym2, nat_cd="000"):
    data = {
        "qid": qid, "SGG_CD": "", "SGG_NM": "", "NAT_CD": nat_cd,
        "BASE_YM1": ym1, "BASE_YM2": ym2, "srchAreaDate": "1", "tabDiv": "2",
    }
    r = requests.post(URL, data=data, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.json()["list"]


def add_months(ym, n):
    y, m = int(ym[:4]), int(ym[4:])
    t = y * 12 + (m - 1) + n
    return f"{t // 12}{t % 12 + 1:02d}"


def pct(cur, prev):
    return (cur / prev - 1) * 100 if prev else float("nan")


def collect(target_ym=None):
    # 최신월을 모르면 최근 14개월을 받아 가장 마지막 월을 사용
    end = target_ym or datetime.now().strftime("%Y%m")
    start = add_months(end, -13)

    tot_amt = {x["BASE_YM"]: x["CARD_COMPT_AMT"] for x in fetch("BY_TH_MEDIC_002_001_AMT", start, end)}
    tot_cnt = {x["BASE_YM"]: x["CARD_COMPT_CNT"] for x in fetch("BY_TH_MEDIC_002_001_CNT", start, end)}
    sub_amt = fetch("BY_TH_MEDIC_002_002_AMT", start, end)
    sub_cnt = fetch("BY_TH_MEDIC_002_002_CNT", start, end)

    ym = target_ym or max(tot_amt)
    yoy, mom = add_months(ym, -12), add_months(ym, -1)

    def by(rows, dept, key):
        return {x["BASE_YM"]: x for x in rows if x["KTO_CATE_SCLS_NM"] == dept}

    skin_amt = by(sub_amt, "피부과", "CARD_COMPT_AMT")
    skin_cnt = by(sub_cnt, "피부과", "CARD_COMPT_CNT")

    return {
        "base_ym": ym,
        "total_amt_mil": tot_amt[ym] / 1000,  # 천원 -> 백만원
        "total_amt_yoy": pct(tot_amt[ym], tot_amt.get(yoy)),
        "total_amt_mom": pct(tot_amt[ym], tot_amt.get(mom)),
        "total_cnt": tot_cnt[ym],
        "total_cnt_yoy": pct(tot_cnt[ym], tot_cnt.get(yoy)),
        "total_cnt_mom": pct(tot_cnt[ym], tot_cnt.get(mom)),
        "skin_amt_mil": skin_amt[ym]["CARD_COMPT_AMT"] / 1e6,  # 원 -> 백만원
        "skin_amt_yoy": pct(skin_amt[ym]["CARD_COMPT_AMT"], skin_amt.get(yoy, {}).get("CARD_COMPT_AMT")),
        "skin_amt_mom": pct(skin_amt[ym]["CARD_COMPT_AMT"], skin_amt.get(mom, {}).get("CARD_COMPT_AMT")),
        "skin_amt_share": skin_amt[ym]["MCLS_AMT_RATE"],
        "skin_cnt": skin_cnt[ym]["CARD_COMPT_CNT"],
        "skin_cnt_yoy": pct(skin_cnt[ym]["CARD_COMPT_CNT"], skin_cnt.get(yoy, {}).get("CARD_COMPT_CNT")),
        "skin_cnt_mom": pct(skin_cnt[ym]["CARD_COMPT_CNT"], skin_cnt.get(mom, {}).get("CARD_COMPT_CNT")),
        "skin_cnt_share": skin_cnt[ym]["MCLS_CNT_RATE"],
    }


def report(d):
    y, m = d["base_ym"][:4], int(d["base_ym"][4:])
    return f"""💰 의료 관광 소비액
{y}년 {m}월 의료 관광 소비액 {d['total_amt_mil']:,.0f}백만 원
(YoY {d['total_amt_yoy']:+.1f}%, MoM {d['total_amt_mom']:+.1f}%)

🧾 의료 관광 소비건수
{y}년 {m}월 의료 관광 소비건수 {d['total_cnt']:,.0f}건
(YoY {d['total_cnt_yoy']:+.1f}%, MoM {d['total_cnt_mom']:+.1f}%)

💆 피부과 소비액
{y}년 {m}월 의료 관광 피부과 소비액 {d['skin_amt_mil']:,.0f}백만 원
(YoY {d['skin_amt_yoy']:+.1f}%, MoM {d['skin_amt_mom']:+.1f}%)
→ {m}월 전체 소비액 중 {d['skin_amt_share']:.1f}% 비중

💆 피부과 소비건수
{y}년 {m}월 의료 관광 피부과 소비건수 {d['skin_cnt']:,.0f}건
(YoY {d['skin_cnt_yoy']:+.1f}%, MoM {d['skin_cnt_mom']:+.1f}%)
→ {m}월 전체 소비건수 중 {d['skin_cnt_share']:.1f}% 비중"""


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else None
    print(report(collect(target)))
