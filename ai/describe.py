"""변수 이름·값을 사람이 읽는 한국어로 (그림·규칙·보고서 공통)."""
from __future__ import annotations

NAMES = {"gap_start": "소득 공백 시작월", "gap_months": "소득 공백 기간(개월)",
         "reemployment_ratio": "재취업 소득 비율", "gap_extra_spending": "공백 중 추가지출(원/월)",
         "inflation": "물가상승률", "housing_growth": "주택가격 상승률",
         "real_income_gap": "실질 소득 차이(소득 증가율 - 물가)", "home_price": "집값(매입 예산 대비 비율)"}
SHORT = {"gap_start": "공백 시작", "gap_months": "공백 기간", "reemployment_ratio": "재취업 소득 비율",
         "gap_extra_spending": "공백 중 추가지출", "inflation": "물가", "housing_growth": "주택가격 상승",
         "real_income_gap": "실질 소득 차이", "home_price": "집값(예산 대비)"}
PCT = {"inflation", "housing_growth", "reemployment_ratio", "home_price"}   # home_price = 예산 대비 비율 (D-041)
PCT_POINT = {"real_income_gap"}
CAUSES = {"jeonse": "전세 이전", "home": "자가 매입", "car": "차량 교체", "tuition": "자녀 대학 등록금",
          "birth": "출산", "marriage": "결혼", "gap": "소득 공백 중", "spouse_leave": "배우자 소득 감소(육아휴직 등)",
          "stock": "스톡옵션 행사", "drift": "누적 적자(서서히 바닥)", "other": "기타", None: "실패 없음"}
FAIL_TYPES = {"jeonse": "전세 이전 해", "home": "자가 매입 해", "other": "그 밖의 해", None: "실패 없음"}


def won(v: float) -> str:
    v = float(v)
    if abs(v) >= 1e8:
        return f"{v / 1e8:.2f}억"
    return f"{v / 1e4:,.0f}만"


def value(name: str, v) -> str:
    if name == "gap_start":
        return str(v)
    if name == "gap_months":
        return f"{float(v):.0f}개월"
    if name in PCT:
        return f"{float(v) * 100:.1f}%"
    if name in PCT_POINT:
        return f"{float(v) * 100:+.1f}%p"
    return won(v)
