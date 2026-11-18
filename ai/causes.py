"""처음 실패한 달의 원인 분류 (DECISIONS D-028).

그 달에 전달보다 가장 크게 나빠진 항목(유출 증가 또는 유입 감소)을 찾아 생애 사건으로 이름 붙인다.
- 일회성 지출(event_outflow)이면 그해 annual의 내역(주거 이동·차량 교체·출산·결혼 등)에서 가장 큰 것
- 자가 매입 해 1월의 원금 상환 급증은 전세대출 상환 → 자가 매입
- 자녀비 급증은 대학 등록금(일시 납부)
- 근로 기간인데 고객 소득이 0이면 소득 공백 중
- 가장 크게 나빠진 항목도 SHOCK_MIN 미만이면 한 번의 충격이 아니라 "누적 적자"(현금이 서서히 줄어 바닥)
소득 공백 중·누적 적자이면 직전 12개월 안의 가장 큰 사건을 recent_event로 함께 남긴다 (예: 전세 이전 뒤 공백 중 바닥).
"""
from __future__ import annotations

SHOCK_MIN = 1_000_000      # 이보다 작은 월 변화는 "충격"으로 보지 않는다 (AI가 정한 분류 기준)
LOOKBACK = 12

OUTFLOWS = ("living", "rent", "maintenance", "insurance", "child_cost", "parent_support", "loan_interest",
            "loan_principal", "pension_paid", "event_outflow")
INFLOWS = ("client_income", "spouse_income", "other_inflow")
EVENTS = {"housing_payment": None, "car_replacement": "car", "birth_cost": "birth", "marriage_cost": "marriage",
          "gap_extra_cost": "gap", "stock_exercise": "stock"}
LIFE_EVENTS = {"jeonse", "home", "car", "tuition", "birth", "marriage", "spouse_leave", "stock"}


def _shock(result: dict, cfg: dict, k: int) -> tuple[str, str, float]:
    """k번째 달의 (원인, 가장 크게 나빠진 항목, 그 금액). 소득 공백 판정은 하지 않는다."""
    mon = result["monthly"]
    cur, prev = mon[k], mon[max(k - 1, 0)]
    d = {c: cur[c] - prev[c] for c in OUTFLOWS}
    d.update({c: prev[c] - cur[c] for c in INFLOWS})
    item = max(d, key=d.get)
    if d[item] < SHOCK_MIN:
        return "drift", item, d[item]
    L = cfg["life_events"]
    year = int(cur["month"][:4])
    if item == "event_outflow":
        ann = next(a for a in result["annual"] if a["year"] == year)
        parts = {c: ann[c] for c in EVENTS if ann.get(c)}
        top = max(parts, key=parts.get) if parts else None
        if top == "housing_payment":
            cause = "jeonse" if year == L["jeonse"]["year"] else "home" if year == L["home_purchase"]["year"] else "other"
        else:
            cause = EVENTS.get(top, "other")
    elif item == "loan_principal" and year == L["home_purchase"]["year"]:
        cause = "home"
    elif item == "child_cost":
        cause = "tuition"
    elif item == "spouse_income":
        cause = "spouse_leave"
    else:
        cause = "other"
    return cause, item, d[item]


def failure_cause(result: dict, cfg: dict, month: str) -> dict:
    mon = result["monthly"]
    k = next(i for i, m in enumerate(mon) if m["month"] == month)
    retire_year = cfg["client"]["birth_year"] + cfg["client"]["retirement_age"]
    in_gap = mon[k]["client_income"] == 0 and int(month[:4]) < retire_year
    cause, item, amount = ("gap", "client_income", 0.0) if in_gap else _shock(result, cfg, k)
    recent = None
    if cause in ("gap", "drift"):
        best = 0.0
        for j in range(max(k - LOOKBACK, 1), k):
            c, _, a = _shock(result, cfg, j)
            if c in LIFE_EVENTS and a > best:
                recent, best = {"cause": c, "month": mon[j]["month"], "won": a}, a
    return {"cause": cause, "trigger_item": item, "trigger_won": amount, "recent_event": recent,
            "net_12m_before": sum(m["net_cashflow"] for m in mon[max(k - 12, 0):k])}
