"""연금 세금 (11-07 최종안 계산 기준, DECISIONS D-041). `meta.calc_rules: final_2611`에서만 쓴다.

최종안 「세금과 연금 인출의 처리」 문장을 옮긴 것이다. 세법 값은 base.yaml `pension.tax`에서 읽는다.
- 공적연금: 사람별로 전액 과세대상, 연금소득공제 → 기본공제 → 70세 이상 경로우대 → 기본세율 × (1 + 지방세).
  현행 명목 구간·공제액을 미래에도 그대로 쓴다(최종안: "보수적 계산"). 별도 세액공제 없음.
- 사적연금(연금저축, DC 운용수익): 나이별 세율(지방세 포함). 사람별 연간 과세대상이 기준을 넘으면 그해 전체를 분리과세율로.
- DC 퇴직급여 재원: 이연퇴직소득세율 × 실제 수령연차별 비율.
"""
from __future__ import annotations


def pension_income_deduction(income: float, table: list, cap: float) -> float:
    """연금소득공제. table = [[구간 상한, 구간 시작 공제액, 초과분 공제율], ...] (상한 null = 끝)."""
    if income <= 0:
        return 0.0
    lower = 0.0
    for upper, base, rate in table:
        if upper is None or income <= upper:
            return min(cap, base + (income - lower) * rate)
        lower = upper
    raise ValueError("연금소득공제 표에 끝 구간(상한 null)이 없음")


def progressive_tax(base: float, brackets: list) -> float:
    """기본세율. brackets = [[구간 상한, 세율], ...] (상한 null = 끝). 국세만."""
    tax, lower = 0.0, 0.0
    for upper, rate in brackets:
        top = base if upper is None else min(base, upper)
        if top > lower:
            tax += (top - lower) * rate
        if upper is None or base <= upper:
            break
        lower = upper
    return tax


def public_pension_tax(annual_income: float, age: int, t: dict) -> float:
    """공적연금 한 사람의 연간 세금(지방세 포함)."""
    if annual_income <= 0:
        return 0.0
    ded = pension_income_deduction(annual_income, t["pension_income_deduction"], t["pension_income_deduction_cap"])
    base = annual_income - ded - t["basic_deduction"]
    if age >= t["elderly_age"]:
        base -= t["elderly_deduction"]
    base = max(0.0, base)
    return progressive_tax(base, t["income_tax_brackets"]) * (1 + t["local_tax_rate"])


def private_rate(age: int, t: dict) -> float:
    """사적연금 나이별 세율(지방세 포함). private_rates = [[이 나이 이상, 세율], ...] 높은 나이부터."""
    for from_age, rate in sorted(t["private_rates"], key=lambda x: -x[0]):
        if age >= from_age:
            return rate
    raise ValueError("사적연금 세율 표에 해당 나이가 없음")


def retirement_ratio(actual_year: int, t: dict) -> float:
    """퇴직급여 재원의 실제 수령연차별 이연퇴직소득세 비율. retirement_ratios = [[이 연차 이상, 비율], ...]."""
    for from_year, ratio in sorted(t["retirement_ratios"], key=lambda x: -x[0]):
        if actual_year >= from_year:
            return ratio
    raise ValueError("퇴직소득 비율 표에 해당 연차가 없음")
