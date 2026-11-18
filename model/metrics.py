"""결과 지표 (model/SPEC.md v1.0 §9 = 엑셀 `출력` A·B·C표 + 엔진 전용 D).

입력은 `simulate()` 결과와 cfg. 숫자만 돌려준다(표시 문자열은 보고서 쪽에서 만든다).
부족액 부호: 필요 − 가용, 양수 = 부족 (D-008).
"""
from __future__ import annotations

from model.cashflow import index, ym
from model.loan import excel_round


def _shortfall(need: float, linked: float, available: float) -> dict:
    own = max(0.0, need - linked)
    return {"need": need, "linked_funds": linked, "own_funds_needed": own,
            "available": available, "shortfall": own - available}


def _restored_month(monthly: list[dict], start_pos: int) -> str | None:
    for r in monthly[start_pos:]:
        if r["emergency_target"] is None:
            return None
        if r["cash"] >= r["emergency_target"]:
            return r["month"]
    return None


def _jeonse_safety(cfg, ann, mon, mpos, prev_cash, base_year):
    """전세 입주 직후 안전자금 여유 (엑셀 v3 확인_1103 ③ F46, D-037). 양수 = 여유.

    입주 직후 현금(직전연도 말 현금 + 기존 보증금 반환 + 전세대출 − 보증금)
    − 6개월 × (그해 생활·전세 관리비·부부 보장성 + 전세대출 이자 + 1월 신용대출 상환) − 예비비.
    엔진 D-018 지표(1월 말 현금 vs 그 달 비상자금 목표)와 시점·식이 다르다.
    """
    L, pm, eco = cfg["life_events"], cfg["post_marriage"], cfg["economy"]
    jy, j = L["jeonse"]["year"], L["jeonse"]
    if jy not in ann or prev_cash(jy) is None or jy < L["marriage"]["year"]:
        return None
    other = pm["household_spending_monthly"] - pm["rent_monthly"] - pm["maintenance_monthly"] \
        - pm["protection_insurance_monthly"]
    monthly = (other + pm["jeonse_maintenance_monthly"] + pm["protection_insurance_monthly"]) \
        * index(eco["inflation"], base_year, jy)
    k = mpos.get(f"{jy}-01")
    credit = 0.0
    if k is not None:
        r = mon[k]
        credit = r["loan_interest"] - j["loan"] * j["loan_rate"] / 12 + r["loan_principal"]
    cash_in = prev_cash(jy) + cfg["assets"]["rent_deposit"] + j["loan"] - j["deposit"]
    months = cfg["plan"]["emergency_fund_months"]
    return cash_in - months * (monthly + j["loan"] * j["loan_rate"] / 12 + credit) - j.get("moving_reserve", 0)


def _home_safety(cfg, ann, prev_cash, home_c):
    """자가 거래일 안전자금 여유 (엑셀 v3 확인_1103 ③-2 B63, D-037). 양수 = 여유.

    거래 직후 현금(직전연도 말 현금 − (총 매입비 − 주담대 − 순보증금))
    − 6개월 × (그해 생활·관리·보험·자녀·부모지원 월평균 + 주담대 월 원리금(원 반올림)).
    """
    hp = cfg["life_events"]["home_purchase"]
    hy = hp["year"]
    if hy not in ann or prev_cash(hy) is None:
        return None
    a = ann[hy]
    price = hp["price_present_value"] * hp.get("price_ratio", 1.0) * index(cfg["economy"]["housing_growth"], min(ann), hy)
    loan = price * hp["max_ltv"]
    r, n = hp["mortgage_rate"] / 12, hp["mortgage_years"] * 12
    pmt = excel_round(loan * r / (1 - (1 + r) ** -n) if r else loan / n)
    spend = (a["living"] + a["maintenance"] + a["insurance"] + a["child_cost"] + a["parent_support"]) / 12
    after = prev_cash(hy) - (home_c["need"] - home_c["linked_funds"])
    return after - cfg["plan"]["emergency_fund_months"] * (spend + pmt)


def compute(result: dict, cfg: dict) -> dict:
    ann = {r["year"]: r for r in result["annual"]}
    years = sorted(ann)
    base_year, last_year = years[0], years[-1]
    mon = result["monthly"]
    mpos = {r["month"]: i for i, r in enumerate(mon)}
    L, so, plan = cfg["life_events"], cfg["stock_option"], cfg["plan"]
    birth = cfg["client"]["birth_year"]
    retire_year = birth + cfg["client"]["retirement_age"]
    jy, hy, my = L["jeonse"]["year"], L["home_purchase"]["year"], L["marriage"]["year"]
    start_idx = ym(cfg["meta"]["start"])
    loans = result["loan_schedule"]
    target0 = result["emergency_target_base_year"]

    def prev_cash(y):
        return ann[y - 1]["cash_end"] if y - 1 in ann else None

    def month_label(idx):
        y, m = divmod(idx - 1, 12)
        return f"{y}-{m + 1:02d}"

    # ---- C. 목표부족액 ----
    C = {}
    pre = plan["loan_prepayment"]
    if pre.get("amount") and pre.get("month"):
        k = mpos[str(pre["month"])]
        r, before = mon[k], mon[k - 1]["cash"]
        lr = next(x for x in loans if start_idx + x["n"] == ym(pre["month"]))
        fee = excel_round(lr["prepayment"] * cfg["liabilities"]["credit_loan"]["prepayment_fee"])
        need = lr["interest"] + lr["principal"] + lr["prepayment"] + fee
        dep = sum(d["amount"] + excel_round(d["amount"] * d["rate_after_tax"] * d["term_months"] / 12)
                  for d in (cfg["assets"]["deposit_a"], cfg["assets"]["deposit_b"]) if str(d["maturity"]) == str(pre["month"]))
        avail = before + r["client_income"] + r["spouse_income"] - r["living"] - r["rent"] - r["maintenance"] \
            - r["insurance"] - r["pension_paid"]
        C["credit_loan"] = {"year": (ym(pre["month"]) - 1) // 12, **_shortfall(need, dep, avail)}
    C["emergency"] = {"year": base_year, **_shortfall(target0, 0.0, ann[base_year]["cash_end"])}
    m_row = ann[my]
    C["marriage"] = {"year": my, **_shortfall(m_row["marriage_cost"], m_row["spouse_cash"], prev_cash(my))}
    j_row = ann[jy]
    C["jeonse"] = {"year": jy, **_shortfall(j_row["housing_payment"], j_row["loan_drawdown"] + j_row["deposit_return"],
                                            prev_cash(jy))}
    h_row = ann[hy]
    jeonse_repay = L["jeonse"]["loan"] if hy > jy else 0
    C["home"] = {"year": hy, **_shortfall(h_row["housing_payment"],
                                          h_row["loan_drawdown"] + h_row["deposit_return"] - jeonse_repay, prev_cash(hy))}
    # 노후 (D-037, 엑셀 v3): 평가시점 = 은퇴연도 초(= 직전연도 말). 필요액·준비자금 모두 세후
    tax = cfg["pension"]["withdrawal_tax_rate"]
    pen0, cash0 = ann[retire_year - 1]["pension_end"], max(0.0, ann[retire_year - 1]["cash_end"])
    need_ret = sum(ann[y]["retirement_need_pv"] for y in years)
    ready = pen0 * (1 - tax) + cash0
    C["retirement"] = {"year": retire_year, **_shortfall(need_ret, 0.0, ready)}
    # 엑셀 v2 방식 참고값: 필요액을 세전 환산, 준비자금은 연금 세전 + 현금
    need_pre = sum(ann[y]["retirement_need_pv_pretax"] for y in years)
    ret_pre = _shortfall(need_pre, 0.0, pen0 + cash0)
    births = L["child"]["birth_years"]
    tu = next((r for r in cfg["child_costs_monthly"] if r.get("tuition_annual")), None)
    if births and tu:
        y0 = births[0] + tu["ages"][0]
        mult = cfg["shocks"]["education_cost_multiplier"]
        need = sum(tu["tuition_annual"] * mult * index(cfg["economy"]["education_inflation"], base_year, y)
                   for y in range(y0, births[0] + tu["ages"][1] + 1))
        C["tuition_child1"] = {"year": y0, **_shortfall(need, 0.0, prev_cash(y0))}
    st = result["stock"]
    if so["exercise_shares"]:
        ey = (ym(so["exercise_month"]) - 1) // 12
        cost = so["exercise_shares"] * so["strike"] if st["exercised"] else 0.0
        C["stock_exercise"] = {"year": ey, **_shortfall(cost, 0.0, prev_cash(ey) - target0)}
    else:
        C["stock_exercise"] = None                 # 엑셀 "해당 없음"

    # ---- A. 핵심 결과 ----
    cash_end = [(ann[y]["cash_end"], y) for y in years]
    min_cash = min(c for c, _ in cash_end)
    min_year = next(y for c, y in cash_end if c == min_cash)          # 같은 값이면 앞 연도 (엑셀 MATCH)
    neg = next((ann[y]["age"] for y in years if ann[y]["cash_end"] < 0), None)
    mmin = min(mon, key=lambda r: r["cash"])
    payoff = month_label(start_idx + loans[-1]["n"]) if loans else None
    stop = sum(ann[y]["pension_stop_months"] for y in years)
    if not so["exercise_shares"]:
        stock = {"status": "not_purchased"}
    elif st["lapsed"] or not st["exercised"]:
        stock = {"status": "lapsed"}
    else:
        sale = sum(ann[y]["stock_sale"] for y in years)
        exc = sum(ann[y]["stock_exercise"] for y in years)
        stock = {"status": "exercised", "exercise_year": st["exercise_year"], "sale_year": st["sale_year"],
                 "net_inflow": sale - exc}
    A = {
        "credit_loan_payoff_month": payoff,
        "credit_loan_total_interest": sum(x["interest"] for x in loans),
        "cash_end_base_year": ann[base_year]["cash_end"],
        "emergency_target_base_year": target0,
        "emergency_surplus_base_year": ann[base_year]["cash_end"] - target0,
        "min_cash_end": min_cash, "min_cash_end_year": min_year,
        "min_cash_month": mmin["cash"], "min_cash_month_label": mmin["month"],
        "cash_negative_first_age": neg,
        "jeonse_shortfall": C["jeonse"]["shortfall"], "home_shortfall": C["home"]["shortfall"],
        "debt_base_year_end": ann[base_year]["debt_total"], "debt_jeonse_year_end": ann[jy]["debt_total"],
        "debt_home_year_end": ann[hy]["debt_total"],
        "pension_stop_months": stop, "pension_contributions_maintained": stop == 0,
        "retirement_ready_funds": ready, "retirement_shortfall": C["retirement"]["shortfall"],
        "retirement_ready_funds_pretax_ref": ret_pre["available"],
        "retirement_shortfall_pretax_ref": ret_pre["shortfall"],
        "jeonse_move_safety_surplus": _jeonse_safety(cfg, ann, mon, mpos, prev_cash, base_year),
        "home_move_safety_surplus": _home_safety(cfg, ann, prev_cash, C["home"]),
        "stock_option": stock,
        "tax_credit_ref_total": sum(ann[y]["tax_credit_ref"] for y in years),
    }

    # ---- B. 은퇴 결과 ----
    depleted = next((ann[y]["age"] for y in years if ann[y]["pension_depleted_age"] is not None), None)
    unfunded = sum(ann[y]["retirement_unfunded"] for y in years)
    if neg is None and depleted is None:
        verdict = "cash_and_pension_last"
    elif neg is None:
        verdict = "cash_covers_after_pension"
    else:
        verdict = "cash_shortage"
    r0 = ann[retire_year]
    B = {
        "retire_year": retire_year, "retire_age": cfg["client"]["retirement_age"],
        "pension_before_retirement": ann[retire_year - 1]["pension_end"],
        "cash_before_retirement": ann[retire_year - 1]["cash_end"],
        "first_year_retirement_living": r0["retirement_living"],
        "first_year_public_pension": r0["public_pension"],
        "first_year_pension_withdrawal_net": r0["pension_withdrawal_net"],
        "retirement_need": need_ret,
        "retirement_need_pretax_ref": need_pre,
        "pension_depleted_age": depleted,
        "financial_assets_depleted_age": next((ann[y]["age"] for y in years
                                               if ann[y]["financial_assets_depleted_age"] is not None), None),
        "retirement_unfunded_total": unfunded,
        "final_cash": ann[last_year]["cash_end"], "final_net_worth": ann[last_year]["net_worth"],
        "verdict": verdict,
        "public_pension_unverified": bool(cfg["pension"]["public"]["include"]),
    }

    # ---- D. 엔진 전용 (D-018) ----
    D = {}
    for key, y in (("jeonse", jy), ("home", hy)):
        k = mpos.get(f"{y}-01")
        r = mon[k] if k is not None else None
        if r is None or r["emergency_target"] is None:
            D[key] = None
            continue
        D[key] = {"month": r["month"], "emergency_target": r["emergency_target"], "cash": r["cash"],
                  "emergency_gap_after_move": r["emergency_gap"],
                  "emergency_restored_month": _restored_month(mon, k)}
    if st["exercised"]:
        r = mon[mpos[str(so["exercise_month"])]]
        D["stock_breach"] = r["emergency_target"] is not None and r["cash"] < r["emergency_target"]
    else:
        D["stock_breach"] = None

    return {"A": A, "B": B, "C": C, "D": D}
