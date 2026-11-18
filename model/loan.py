"""대출 계산: 원리금균등 상환과 추가상환 후 재산정.

기획안 5장의 "정상 상환 → 12월 500만 추가상환 → 잔여 기간 재산정"을 구현.
월말 상환, 월 이율 = 연이율/12 근사. 금융기관의 일할이자·원 단위 처리와 다를 수 있다.
"""
from __future__ import annotations

import math


def annuity_payment(principal: float, annual_rate: float, months: int) -> float:
    if months <= 0:
        return 0.0
    r = annual_rate / 12
    if r == 0:
        return principal / months
    return principal * r / (1 - (1 + r) ** -months)


def excel_round(x: float) -> float:
    """엑셀 ROUND(x, 0): 0.5는 0에서 먼 쪽으로 (파이썬 round는 짝수 쪽)."""
    return float(math.floor(abs(x) + 0.5)) * (1 if x >= 0 else -1)


def schedule(balance: float, annual_rate: float, months: int,
             prepay_amount: float | str = 0, prepay_after: int | None = None,
             round_won: bool = False) -> list[dict]:
    """월별 상환 일정.

    prepay_after: 몇 번째 정상 상환 직후에 추가상환하는지 (예: 2 → 11·12월 상환 후)
    prepay_amount: 금액 또는 "all"(잔액 전액)
    추가상환 후에는 남은 회차로 상환액을 재산정한다.
    round_won: 엑셀 `신용대출_월별` 방식 [SPEC D22]. 매월 남은 회차로 ROUND(PMT)를 다시 구하고
    이자도 ROUND, 마지막 회차는 잔액 전부를 원금으로 낸다.
    """
    if round_won:
        return _schedule_excel(balance, annual_rate, months, prepay_amount, prepay_after)
    r = annual_rate / 12
    pmt = annuity_payment(balance, annual_rate, months)
    rows = []
    remaining = months
    k = 0
    while balance > 0.5 and remaining > 0:
        k += 1
        interest = balance * r
        principal = min(pmt - interest, balance)
        balance -= principal
        remaining -= 1
        prepay = 0.0
        if prepay_after is not None and k == prepay_after:
            prepay = balance if prepay_amount == "all" else min(float(prepay_amount), balance)
            balance -= prepay
            pmt = annuity_payment(balance, annual_rate, remaining)
        rows.append({"n": k, "payment": interest + principal, "interest": interest,
                     "principal": principal, "prepayment": prepay, "balance": balance})
    return rows


def _schedule_excel(balance, annual_rate, months, prepay_amount, prepay_after):
    r = annual_rate / 12
    rows = []
    for k in range(1, months + 1):
        if balance <= 0:
            break
        interest = excel_round(balance * r)
        pmt = excel_round(annuity_payment(balance, annual_rate, months - k + 1))
        principal = balance if k >= months else min(balance, pmt - interest)
        balance -= principal
        prepay = 0.0
        if prepay_after is not None and k == prepay_after:
            prepay = balance if prepay_amount == "all" else min(float(prepay_amount), balance)
            balance -= prepay
        rows.append({"n": k, "payment": interest + principal, "interest": interest,
                     "principal": principal, "prepayment": prepay, "balance": balance})
    return rows
