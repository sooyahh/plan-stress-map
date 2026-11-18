"""현금흐름 엔진 (model/SPEC.md v1.0).

엑셀 v2와 같은 규칙: 현금 계정 하나, 소득·지출·이벤트는 월별, 여유자금 이자·연금 운용수익·
은퇴 후 연금 인출은 연 1회 (SPEC §5 연도 블록). 열 이름은 SPEC §8·§14.1.
모든 숫자는 cfg에서 읽는다. 순수 함수: 같은 입력이면 같은 결과.
"""
from __future__ import annotations

from model.config import ConfigError
from model.loan import excel_round, schedule

ENGINE_VERSION = "2.0"   # v1.1: 기준월 흐름 옵션·세후 노후 지표 (D-037). v2.0: 11-07 최종안 계산 기준 `calc_rules: final_2611` (D-041)
FINAL = "final_2611"     # meta.calc_rules 값. 없으면 엑셀 v2·v3 방식(이전과 같음)

INFLOW_KEYS = ("client_income", "spouse_income", "parental_leave_cut", "deposit_principal",
               "deposit_interest", "insurance_refund", "spouse_cash", "child_benefits",
               "deposit_return", "loan_drawdown", "stock_sale", "tax_credit_cash", "cash_interest",
               "public_pension", "pension_withdrawal_net", "severance_cash_out")
OUTFLOW_KEYS = ("living", "rent", "maintenance", "insurance", "child_cost", "birth_cost",
                "marriage_cost", "parent_support", "car_replacement", "gap_extra_cost",
                "housing_payment", "stock_exercise", "client_pension_paid", "spouse_pension_paid",
                "loan_interest", "loan_principal", "prepayment_fee", "retirement_living", "pension_tax")


# ---------- 시간·율 ----------

def ym(value) -> int:
    """'YYYY-MM' → 월 번호(연×12+월, 엑셀 idx와 같음)."""
    y, m = map(int, str(value).split("-")[:2])
    return y * 12 + m


def rate_at(rate, year: int) -> float:
    """숫자 하나 또는 {연도: 율} (SPEC §2). dict에 없는 연도는 오류."""
    if isinstance(rate, dict):
        if year not in rate:
            raise ConfigError(f"연도별 율에 {year}년 값이 없음")
        return rate[year]
    return rate


def index(rate, base_year: int, year: int) -> float:
    """∏_{k=base+1..year}(1+rate_k). year ≤ base면 1."""
    v = 1.0
    for k in range(base_year + 1, year + 1):
        v *= 1 + rate_at(rate, k)
    return v


# ---------- 입력 정리 ----------

def _gaps(cfg: dict, start_idx: int, work_end_idx: int) -> list[dict]:
    g = cfg["shocks"]["income_gap"]
    items = g if isinstance(g, list) else [g]
    out = []
    for it in items:
        if not it or not it.get("months"):
            continue
        if it.get("who", "client") != "client":
            raise NotImplementedError("배우자 소득 공백은 아직 엔진에 없음 (SPEC §13.1 제외 항목)")
        s = ym(it["start"])
        out.append({"start": s, "end": min(s + it["months"] - 1, work_end_idx), "return": s + it["months"],
                    "ratio": it.get("reemployment_income_ratio", 1.0),
                    "extra": it.get("extra_spending_monthly", 0) + it.get("health_insurance_monthly", 0),
                    "severance": it.get("severance_cash_out", 0),
                    "separation": bool(it.get("separation", False))})
    out.sort(key=lambda d: d["start"])
    return out


def _work_factor(gaps: list[dict], idx: int) -> tuple[float, bool]:
    """(소득 배율, 공백 월 여부). 복귀 후 배율은 지난 공백의 비율을 곱해 이어간다."""
    f = 1.0
    for g in gaps:
        if g["start"] <= idx <= g["end"]:
            return 0.0, True
        if idx >= g["return"]:
            f *= g["ratio"]
    return f, False


def _check_inputs(cfg: dict) -> None:
    pr, dr = cfg["economy"]["pension_return"], cfg["pension"]["dc_return"]
    if pr != dr:
        raise ConfigError("SPEC C11: pension.dc_return과 economy.pension_return이 달라 연금 한 풀(D24)로 계산 불가")
    for d in ("deposit_a", "deposit_b"):
        if "term_months" not in cfg["assets"][d]:
            raise ConfigError(f"assets.{d}.term_months 없음 (SPEC D23)")
    if cfg["stock_option"]["exercise_shares"] and not cfg["stock_option"]["tax_exempt_assumed"]:
        raise NotImplementedError("행사이익 과세 경로는 엔진이 계산하지 않음 (SPEC §0·§6.9)")


# ---------- 본체 ----------

def simulate(cfg: dict) -> dict:
    _check_inputs(cfg)
    eco, A, L = cfg["economy"], cfg["assets"], cfg["life_events"]
    pen, plan, so = cfg["pension"], cfg["plan"], cfg["stock_option"]
    sm, pm, ins = cfg["spending_monthly"], cfg["post_marriage"], cfg["insurance"]
    birth = cfg["client"]["birth_year"]

    start_idx = ym(cfg["meta"]["start"])
    base_year, start_month = divmod(start_idx - 1, 12)
    start_month += 1
    # 기준월 흐름 (D-037): true = 엑셀 v2(기초 잔액 = 기준월 1일, 기준월 수입·지출 반영),
    # false = 엑셀 v3 `시작월CF반영`=0(기초 잔액 = 기준월 말, 다음 달부터 계산). 대출 회차·연금 시작월은 둘 다 기준월 다음 달
    first_month = start_month if cfg["meta"].get("base_month_flow", True) else start_month + 1
    if first_month > 12:
        raise ConfigError("base_month_flow=false는 기준월이 12월이면 쓸 수 없음 (기준연도에 계산할 달이 없음)")
    end_year = birth + cfg["meta"]["end_age"]
    retire_year = birth + cfg["client"]["retirement_age"]
    work_end_idx = retire_year * 12                       # 은퇴 전 마지막 달 (엑셀 근로종료idx)
    gaps = _gaps(cfg, start_idx, work_end_idx)

    infl = lambda y: index(eco["inflation"], base_year, y)
    edu = lambda y: index(eco["education_inflation"], base_year, y)
    cidx = lambda y: index(eco["client_income_growth"], base_year, y)

    marriage_year = L["marriage"]["year"]
    jeonse_year, home_year = L["jeonse"]["year"], L["home_purchase"]["year"]
    births = list(L["child"]["birth_years"])
    if len(births) != L["child"]["count"]:
        raise ConfigError("life_events.child.count와 birth_years 길이가 다름")

    # 신용대출 (D22 원 단위 반올림)
    cl = cfg["liabilities"]["credit_loan"]
    pre = plan["loan_prepayment"]
    pre_after = ym(pre["month"]) - start_idx if pre.get("month") and pre.get("amount") else None
    loan_rows = schedule(cl["balance"], cl["annual_rate"], cl["remaining_months"],
                         prepay_amount=pre.get("amount") or 0, prepay_after=pre_after, round_won=True)
    loan_by_idx = {start_idx + r["n"]: r for r in loan_rows}

    # 주택·주담대
    hp = L["home_purchase"]
    price = hp["price_present_value"] * hp.get("price_ratio", 1.0) * index(eco["housing_growth"], base_year, home_year)
    mortgage = price * hp["max_ltv"]
    m_rate, m_n = hp["mortgage_rate"] / 12, hp["mortgage_years"] * 12
    m_pmt = mortgage * m_rate / (1 - (1 + m_rate) ** -m_n) if m_rate else mortgage / m_n

    # 스톡옵션 (§6.9)
    shares = so["exercise_shares"]
    ex_idx = ym(so["exercise_month"]) if so.get("exercise_month") else None
    w0, w1 = (ym(x) for x in so["exercise_window"])
    lapsed = any(g["separation"] and g["start"] < ex_idx for g in gaps) if shares and ex_idx else False
    exercised = bool(shares) and ex_idx is not None and w0 <= ex_idx <= w1 and not lapsed
    ex_year = (ex_idx - 1) // 12 if ex_idx else None
    sale_year = max(so["sale_year"], ex_year) if exercised else None

    # 저축성보험 (§6.1)
    cancel = plan["cancel_savings_policy"]
    cancel_idx = ym(plan["cancel_month"]) if cancel else None
    sp = ins["savings_policy"]
    refund_rate = sp["surrender_value"] / sp["paid_to_date"]      # D10: 현재 환급 ÷ 납입

    tc = cfg["tax_credit"]
    cb = cfg["child_benefits"]
    pub = pen["public"]
    car = eco["car_replacement"]
    ps = L["parent_support"]
    sep_ins = L["retirement"]["maintenance_insurance_separate"]
    tax = pen["withdrawal_tax_rate"]

    # ---- 11-07 최종안 계산 기준 (D-041). 키가 없으면 이전 동작 ----
    v2 = cfg["meta"].get("calc_rules") == FINAL
    sp_l = L["spouse"]
    sp_birth = sp_l.get("birth_year", birth)
    sp_retire_idx = ym(sp_l["retire_month"]) if sp_l.get("retire_month") else None
    steps = sp_l.get("pay_steps")
    def spouse_pay_factor(y):
        f_ = index(eco["spouse_income_growth"], marriage_year, y)
        if steps:
            s0 = steps["start_step"]
            s_y = min(s0 + max(0, y - marriage_year), steps["max_step"])
            f_ *= steps["table"][s_y] / steps["table"][s0]
        return f_
    refund_fixed = ins["savings_policy"].get("refund_at_cancel")
    term = ins.get("term_life") or {}
    term_m = term.get("monthly", 0)
    term_s = ym(term["start"]) if term_m else None
    term_e = ym(term["end"]) if term_m else None
    moving_cash = L["jeonse"].get("moving_cost_cash", 0)
    birth_inflate = L["child"].get("initial_cost_inflate", False)
    tuition_months = list(L["child"].get("tuition_months", [3, 9]))
    car_month = car.get("month", 1)
    pub_client_start = ym(pub["client_start"]) if pub.get("client_start") else None
    pub_spouse_start = ym(pub["spouse_start"]) if pub.get("spouse_start") else None
    if v2:
        from model import pension_tax as PT
        T = pen["tax"]
        rm_cash = lambda y: (1 + rate_at(eco["deposit_return_after_tax"], y)) ** (1 / 12) - 1
        rm_pen = lambda y: (1 + rate_at(eco["pension_return"], y)) ** (1 / 12) - 1
        ret_months = plan.get("retirement_fund_months", 12)
        lim_start = T["withdrawal_limit_start_year"]
        # 연금계좌 3개 (DC는 퇴직급여 재원 P와 이후 운용수익 R로 나눔)
        acct = {"dc_p": float(A["dc_pension_balance"]), "dc_r": 0.0, "client": 0.0, "spouse": 0.0}
        ret_first_year = None          # DC 퇴직급여 재원을 처음 실제로 받은 해 (수령연차 1)
    transactions = {}

    # 기준월 초 잔액
    cash = float(A["deposit_demand"])
    pension = float(A["dc_pension_balance"])
    ins_savings = float(A["insurance_surrender_value"])
    credit_bal = float(cl["balance"])
    jeonse_bal = mortgage_bal = 0.0
    m_count = 0
    car_value = float(A["car_value"])
    deposits = {d: dict(A[d]) for d in ("deposit_a", "deposit_b")}
    opening_nw = (cash + sum(d["amount"] for d in deposits.values()) + A["stocks_domestic"]
                  + A["rent_deposit"] + car_value + ins_savings + pension - credit_bal)
    opening = {"cash": cash, "deposit_a": deposits["deposit_a"]["amount"],
               "deposit_b": deposits["deposit_b"]["amount"], "stocks_domestic": A["stocks_domestic"],
               "rent_deposit": A["rent_deposit"], "car_value": car_value,
               "insurance_savings": ins_savings, "pension": pension,
               "credit_loan_balance": credit_bal, "net_worth": opening_nw}

    monthly, annual, checks, stock_log = [], [], [], []
    prev_year_sums: dict | None = None
    emergency_2026 = None

    for y in range(base_year, end_year + 1):
        months = list(range(first_month if y == base_year else 1, 13))
        age = y - birth
        married = y >= marriage_year
        retired = y >= retire_year
        I, C, S = infl(y), cidx(y), edu(y)
        cash_start, pension_start = cash, pension
        yr = {k: 0.0 for k in INFLOW_KEYS + OUTFLOW_KEYS}
        dc_y = 0.0
        work_before = gap_m = work_after = 0
        rows_y = []
        sev_idx = None
        rent_paid_y = 0.0
        # 세액공제 참고값 (§6.10): 전년 납입·월세 기준, 그해 값
        if prev_year_sums is None:
            tax_ref = 0.0
        else:
            tax_ref = (min(prev_year_sums["client_pension_paid"], tc["pension_limit_each"]) * tc["client_pension_rate"]
                       + min(prev_year_sums["spouse_pension_paid"], tc["pension_limit_each"]) * tc["spouse_pension_rate"]
                       + min(prev_year_sums["rent"], tc["rent_limit"]) * tc["rent_rate"])

        for m in months:
            idx = y * 12 + m
            f = {k: 0.0 for k in INFLOW_KEYS + OUTFLOW_KEYS}
            extra = {"protection": 0.0, "housing_loan_payment": 0.0}

            # 소득 (§6.13)
            working = idx <= work_end_idx
            factor, in_gap = _work_factor(gaps, idx) if working else (0.0, False)
            if working:
                if in_gap:
                    gap_m += 1
                elif factor == 1.0 and not any(idx >= g["return"] for g in gaps):
                    work_before += 1
                else:
                    work_after += 1
            f["client_income"] = cfg["income"]["client_net_monthly"] * C * factor
            dc = cfg["income"]["client_gross_annual"] * C * pen["dc_employer_rate"] / 12 * factor
            sp_working = married and not retired and (sp_retire_idx is None or idx <= sp_retire_idx)
            if sp_working:
                f["spouse_income"] = sp_l["net_monthly_at_marriage"] * spouse_pay_factor(y)
                f["spouse_pension_paid"] = pm["personal_pension_each"]
            for b in births:
                if y == b and m <= min(12, L["child"]["spouse_parental_leave_months"]):
                    f["parental_leave_cut"] -= sp_l["net_monthly_at_marriage"] - L["child"]["spouse_net_during_leave"]

            # 개인연금 (§6.10): 기준월 다음 달부터, 고객 근무 월
            if working and not in_gap and idx > start_idx:
                own = plan["personal_pension_monthly"]
                f["client_pension_paid"] = max(own, pm["personal_pension_each"]) if married else own

            # 정기 지출 (§6.5)
            if not retired:
                other = (pm["household_spending_monthly"] - pm["rent_monthly"] - pm["maintenance_monthly"]
                         - pm["protection_insurance_monthly"]) if married else \
                        (sum(sm.values()) - sm["rent"] - sm["maintenance"] - sm["insurance"])
                f["living"] = other * I
            else:
                f["retirement_living"] = L["retirement"]["couple_monthly_spending_present_value"] * I
            keep_fixed = not retired or sep_ins
            if y < jeonse_year:
                f["rent"] = (pm["rent_monthly"] if married else sm["rent"]) * I
                rent_paid_y += f["rent"]
                maint = pm["maintenance_monthly"] if married else sm["maintenance"]
            elif y < home_year:
                maint = pm["jeonse_maintenance_monthly"]
            else:
                maint = hp["maintenance_monthly"]
            if keep_fixed:
                f["maintenance"] = maint * I
                extra["protection"] = (pm["protection_insurance_monthly"] if married
                                       else sum(ins["protection"].values())) * I
            f["insurance"] = extra["protection"]
            if cancel:
                if idx < cancel_idx:
                    f["insurance"] += sp["monthly_premium"]
                    if refund_fixed is not None:
                        ins_savings += sp["monthly_premium"]       # 재무상태표 = 납입원가 (최종안)
                elif idx == cancel_idx:
                    f["insurance_refund"] = ins_savings if refund_fixed is None else refund_fixed
                    ins_savings = 0.0
            elif not retired:
                f["insurance"] += sp["monthly_premium"]
                ins_savings += sp["monthly_premium"] * refund_rate

            if term_m and term_s <= idx <= term_e:
                f["insurance"] += term_m                            # 정기보험, 고정 명목 (D-041)
            extra["tuition"] = 0.0

            # 자녀 (§6.8)
            for b in births:
                a = y - b
                if 0 <= a:
                    row = next((r for r in cfg["child_costs_monthly"] if r["ages"][0] <= a <= r["ages"][1]), None)
                    if row:
                        mult = cfg["shocks"]["education_cost_multiplier"]
                        f["child_cost"] += row["living"] * I + row["education"] * mult * S
                        if m in tuition_months and row.get("tuition_annual"):
                            t_ = row["tuition_annual"] * mult * S / len(tuition_months)
                            f["child_cost"] += t_
                            extra["tuition"] += t_
                    if cb["include"]:
                        ben = (cb["parent_benefit_age0_annual"] if a == 0 else 0) + \
                              (cb["parent_benefit_age1_annual"] if a == 1 else 0) + \
                              (cb["child_allowance_annual"] if a <= cb["child_allowance_last_age"] else 0)
                        f["child_benefits"] += ben / 12
                if y == b and m == 1:
                    f["birth_cost"] += L["child"]["initial_cost"] * (I if birth_inflate else 1)

            # 부모 지원·차량 (§6.8)
            if birth + ps["from_age"] <= y <= ps["end_year"]:
                f["parent_support"] = ps["monthly_present_value"] * I
            if m == car_month and y >= car["first_year"] and (y - car["first_year"]) % car["every_years"] == 0 \
                    and age <= car["last_age"]:
                f["car_replacement"] = car["cost_present_value"] * I - car["disposal_value"]
                car_value = car["cost_present_value"] * I

            # 결혼 (§6.4)
            if y == marriage_year and m == 1:
                f["spouse_cash"] = sp_l["cash_before_marriage"]
                f["marriage_cost"] = L["marriage"]["client_cost"] + L["marriage"]["spouse_cost"]

            # 소득 공백 비용·퇴직금 (§6.13·§6.10)
            for g in gaps:
                if g["start"] <= idx <= g["end"]:
                    f["gap_extra_cost"] += g["extra"]
                if idx == g["start"] and g["severance"]:
                    sev_idx = idx

            # 예금 만기 (§6.3)
            for d in deposits.values():
                if d["amount"] and ym(d["maturity"]) == idx:
                    f["deposit_principal"] += d["amount"]
                    f["deposit_interest"] += excel_round(d["amount"] * d["rate_after_tax"] * d["term_months"] / 12)

            # 신용대출 (§6.2)
            lr = loan_by_idx.get(idx)
            if lr:
                f["loan_interest"] += lr["interest"]
                f["loan_principal"] += lr["principal"] + lr["prepayment"]
                f["prepayment_fee"] += excel_round(lr["prepayment"] * cl["prepayment_fee"])
                credit_bal = lr["balance"]

            # 전세 (§6.6)
            if y == jeonse_year and m == 1:
                f["deposit_return"] += A["rent_deposit"]
                f["loan_drawdown"] += L["jeonse"]["loan"]
                f["housing_payment"] += L["jeonse"]["deposit"] + moving_cash   # 이사·중개·보증료 (D-041, 기본 0)
                jeonse_bal = float(L["jeonse"]["loan"])
            if jeonse_year <= y < home_year and jeonse_bal:
                f["loan_interest"] += jeonse_bal * L["jeonse"]["loan_rate"] / 12
                extra["housing_loan_payment"] = jeonse_bal * L["jeonse"]["loan_rate"] / 12

            # 자가 (§6.7)
            if y == home_year and m == 1:
                f["deposit_return"] += L["jeonse"]["deposit"]
                if home_year > jeonse_year:
                    f["loan_principal"] += jeonse_bal
                    extra["jeonse_repay"] = jeonse_bal
                    jeonse_bal = 0.0
                f["loan_drawdown"] += mortgage
                f["housing_payment"] += price * (1 + hp["acquisition_cost_rate"])
                mortgage_bal = mortgage
            if y >= home_year and mortgage_bal > 0 and m_count < m_n:
                m_count += 1
                mi = mortgage_bal * m_rate
                mp = mortgage_bal if m_count == m_n else m_pmt - mi
                mortgage_bal -= mp
                f["loan_interest"] += mi
                f["loan_principal"] += mp
                extra["housing_loan_payment"] = mi + mp

            # 스톡 (§6.9)
            if exercised and idx == ex_idx:
                f["stock_exercise"] = shares * so["strike"]
                stock_log.append(("exercise", idx))
            if exercised and y == sale_year and m == 12:
                f["stock_sale"] = shares * so["sale_price"] * (1 - so["transaction_cost_rate"])
                stock_log.append(("sale", idx))

            # 공적연금 (§6.10)
            if pub["include"]:
                c_on = idx >= pub_client_start if pub_client_start else age >= pub["start_age"]
                s_on = married and (idx >= pub_spouse_start if pub_spouse_start else age >= pub["start_age"])
                extra["pub_client"] = pub["client_monthly_present_value"] * I if c_on else 0.0
                extra["pub_spouse"] = pub["spouse_monthly_present_value"] * I if s_on else 0.0
                f["public_pension"] = extra["pub_client"] + extra["pub_spouse"]

            # 세액공제 현금 반영 (§6.10, 기본 0)
            if m == 1 and tc["as_cash_inflow"]:
                f["tax_credit_cash"] = tax_ref

            extra.update(credit=credit_bal, jeonse=jeonse_bal, mortgage=mortgage_bal)
            for k in f:
                yr[k] += f[k]
            dc_y += dc
            rows_y.append((idx, m, f, dc, extra))

        # ---- 연 1회 항목 (§5-3) ----
        n_months = len(months)
        cash_interest = max(0.0, cash_start) * rate_at(eco["deposit_return_after_tax"], y) if y > base_year else 0.0
        contrib = yr["client_pension_paid"] + yr["spouse_pension_paid"] + dc_y
        W = 0.0
        if sev_idx is not None:
            W = min(sum(g["severance"] for g in gaps if (g["start"] - 1) // 12 == y), pension_start + contrib)
        r = rate_at(eco["pension_return"], y)
        AX = ((pension_start - W) * r + contrib * r / 2) * n_months / 12
        yr["cash_interest"] = cash_interest
        yr["severance_cash_out"] = W
        AY = 0.0
        if retired:
            other_in = sum(yr[k] for k in INFLOW_KEYS if k != "pension_withdrawal_net")
            out = sum(yr[k] for k in OUTFLOW_KEYS)
            AY = min(max(0.0, pension_start + contrib + AX - W), max(0.0, out - other_in) / (1 - tax))
        V = AY * (1 - tax)
        yr["pension_withdrawal_net"] = V
        ret_y = pen_gross_y = 0.0
        if v2:
            # 최종안 기준 (D-041): 이자·연금 운용·인출은 아래 월별 진행에서 매달 계산
            V = AY = AX = 0.0
            yr["cash_interest"] = yr["pension_withdrawal_net"] = 0.0
            # 공적연금 세금: 사람별 연간 세액을 받은 달에 나눠 낸다
            for who, age_w in (("pub_client", age), ("pub_spouse", y - sp_birth)):
                got = [r_ for r_ in rows_y if r_[4].get(who, 0) > 0]
                if got:
                    t_ = PT.public_pension_tax(sum(r_[4][who] for r_ in got), age_w, T) / len(got)
                    for r_ in got:
                        r_[2]["pension_tax"] += t_
                        yr["pension_tax"] += t_
            if retired:
                k_lim = y - lim_start + 1
                n_lim = T["withdrawal_limit_years"]
                lim_left = {a: (float("inf") if k_lim > n_lim else
                                bal / (n_lim + 1 - k_lim) * T["withdrawal_limit_factor"])
                            for a, bal in (("dc", acct["dc_p"] + acct["dc_r"]), ("client", acct["client"]),
                                           ("spouse", acct["spouse"]))}
                ytd = {"client": 0.0, "spouse": 0.0}
                paid = {"client": 0.0, "spouse": 0.0}

            def _withdraw(net_need: float) -> tuple[float, float]:
                """최종안 인출 순서로 세후 net_need를 마련. (세후 받은 금액, 계좌에서 뺀 금액)."""
                nonlocal ret_first_year
                got_net = got_gross = 0.0
                for a, lim, person in (("dc_p", "dc", None), ("client", "client", "client"),
                                       ("spouse", "spouse", "spouse"), ("dc_r", "dc", "client")):
                    if net_need <= 1e-9:
                        break
                    avail = min(acct[a], lim_left[lim])
                    if avail <= 1e-9:
                        continue
                    if person is None:                      # DC 퇴직급여 재원: 이연퇴직소득세 × 수령연차 비율
                        if ret_first_year is None:
                            ret_first_year = y
                        t_ = T["retirement_tax_rate"] * PT.retirement_ratio(y - ret_first_year + 1, T)
                        g = min(avail, net_need / (1 - t_))
                        tax_ = g * t_
                    else:                                   # 사적연금: 나이별 세율, 기준 초과 시 그해 전체 분리과세
                        rate = PT.private_rate(age if person == "client" else y - sp_birth, T)
                        thr, sr = T["separate_threshold"], T["separate_rate"]
                        u, pd = ytd[person], paid[person]
                        g = net_need / (1 - rate)
                        if u + g > thr:
                            g = (net_need + sr * u - pd) / (1 - sr)
                        g = min(g, avail)
                        tax_ = g * rate if u + g <= thr else sr * (u + g) - pd
                        ytd[person] += g
                        paid[person] += tax_
                    acct[a] -= g
                    lim_left[lim] -= g
                    net_need -= g - tax_
                    got_net += g - tax_
                    got_gross += g
                return got_net, got_gross

        # ---- 월별 잔액 진행 (§5-4) ----
        for idx, m, f, dc, extra in rows_y:
            f["pension_withdrawal_net"] = V / n_months
            if idx == sev_idx:
                f["severance_cash_out"] = W
            if m == 12 and not v2:
                f["cash_interest"] = cash_interest
            cash_before_month = cash
            if v2:
                if y > base_year:
                    f["cash_interest"] = max(0.0, cash) * rm_cash(y)
                    yr["cash_interest"] += f["cash_interest"]
                rp = rm_pen(y)
                ret_m = {a: acct[a] * rp for a in acct}
                ret_y += sum(ret_m.values())
                if retired:
                    acct["dc_r"] += ret_m["dc_p"] + ret_m["dc_r"]     # 은퇴 후 DC 수익 = 운용수익(별도 과세)
                else:
                    acct["dc_p"] += ret_m["dc_p"] + ret_m["dc_r"] + dc  # 퇴직 전 DC 전체 = 퇴직급여 재원
                acct["client"] += ret_m["client"] + f["client_pension_paid"]
                acct["spouse"] += ret_m["spouse"] + f["spouse_pension_paid"]
                if idx == sev_idx:
                    acct["dc_p"] -= W
            inflow = sum(f[k] for k in INFLOW_KEYS)
            outflow = sum(f[k] for k in OUTFLOW_KEYS)
            cash += inflow - outflow
            if not v2:
                pension += f["client_pension_paid"] + f["spouse_pension_paid"] + dc - AY / n_months
                if idx == sev_idx:
                    pension -= W
                if m == 12:
                    pension += AX
            nxt = loan_by_idx.get(idx + 1)
            target = None
            need_m = None
            if v2:
                need_m = (f["living"] + f["retirement_living"] + f["rent"] + f["maintenance"] + f["insurance"]
                          + f["child_cost"] - extra["tuition"] + f["parent_support"] + extra["housing_loan_payment"]
                          + ((nxt["interest"] + nxt["principal"]) if nxt else 0))
                if retired:
                    target = ret_months * need_m
                    if cash < target:
                        got_net, got_gross = _withdraw(target - cash)
                        f["pension_withdrawal_net"] = got_net
                        yr["pension_withdrawal_net"] += got_net
                        pen_gross_y += got_gross
                        cash += got_net
                        inflow += got_net
                elif plan["emergency_fund_target"]:
                    target = plan["emergency_fund_target"]
                else:
                    target = plan["emergency_fund_months"] * need_m
                pension = sum(acct.values())
            elif not retired:
                if plan["emergency_fund_target"]:
                    target = plan["emergency_fund_target"]
                else:
                    target = plan["emergency_fund_months"] * (
                        f["living"] + f["rent"] + f["maintenance"] + extra["protection"]
                        + extra["housing_loan_payment"] + ((nxt["interest"] + nxt["principal"]) if nxt else 0))
            # 거래 직후 현금 (최종안 표: 당월 급여 사용 전) — 전세·자가 1월
            for kind, ty in (("jeonse", jeonse_year), ("home", home_year)):
                if y == ty and m == 1 and kind not in transactions:
                    after = (cash_before_month + f["cash_interest"] + f["deposit_return"] + f["loan_drawdown"]
                             - f["housing_payment"] - extra.get("jeonse_repay", 0.0))
                    six = plan["emergency_fund_months"] * need_m if need_m is not None else None
                    transactions[kind] = {"month": f"{y}-01", "cash_before": cash_before_month,
                                          "interest": f["cash_interest"], "cash_after": after,
                                          "need_6m": six, "surplus": after - six if six is not None else None}
            if y == base_year and m == 12:
                emergency_2026 = target
            monthly.append({
                "month": f"{y}-{m:02d}", "age": age,
                "client_income": f["client_income"], "spouse_income": f["spouse_income"] + f["parental_leave_cut"],
                "public_pension": f["public_pension"], "pension_withdrawal_net": f["pension_withdrawal_net"],
                "other_inflow": inflow - f["client_income"] - f["spouse_income"] - f["parental_leave_cut"]
                                - f["public_pension"] - f["pension_withdrawal_net"],
                "living": f["living"] + f["retirement_living"], "rent": f["rent"], "maintenance": f["maintenance"],
                "insurance": f["insurance"], "child_cost": f["child_cost"], "parent_support": f["parent_support"],
                "loan_interest": f["loan_interest"], "loan_principal": f["loan_principal"],
                "pension_paid": f["client_pension_paid"] + f["spouse_pension_paid"],
                "event_outflow": sum(f[k] for k in ("marriage_cost", "birth_cost", "housing_payment",
                                                    "car_replacement", "stock_exercise", "gap_extra_cost",
                                                    "prepayment_fee")),
                "net_cashflow": inflow - outflow, "cash": cash, "pension": pension, "dc_employer": dc,
                "credit_loan_balance": extra["credit"], "jeonse_loan_balance": extra["jeonse"],
                "mortgage_balance": extra["mortgage"],
                "emergency_target": target,
                "emergency_gap": max(0.0, target - cash) if target is not None else None,
            })

        if v2:
            AX, AY, V = ret_y, pen_gross_y, yr["pension_withdrawal_net"]
        # ---- 연말 기록 (§8.2, §14.1) ----
        inflow_total = sum(yr[k] for k in INFLOW_KEYS)
        outflow_total = sum(yr[k] for k in OUTFLOW_KEYS)
        pension_end = pension_start + contrib + AX - W - AY
        locked = sum(d["amount"] for d in deposits.values() if ym(d["maturity"]) > y * 12 + 12)
        stocks = A["stocks_domestic"] * (1 + rate_at(eco["invest_return_after_tax"], base_year)) ** (
            (13 - first_month) / 12) * index(eco["invest_return_after_tax"], base_year, y)
        stock_value = shares * so["fmv_at_exercise"] if exercised and ex_year <= y < sale_year else 0.0
        if y < jeonse_year:
            housing_asset = A["rent_deposit"]
        elif y < home_year:
            housing_asset = L["jeonse"]["deposit"]
        else:
            housing_asset = price * index(eco["housing_growth"], home_year, y)
        debt = credit_bal + jeonse_bal + mortgage_bal
        out_ret = outflow_total
        row = {
            "year": y, "age": age, "months": n_months,
            "work_months_before_gap": work_before, "gap_months": gap_m, "work_months_after_return": work_after,
            **{k: yr[k] for k in INFLOW_KEYS}, "inflow_total": inflow_total,
            **{k: yr[k] for k in OUTFLOW_KEYS}, "outflow_total": outflow_total,
            "net_cashflow": inflow_total - outflow_total, "cash_start": cash_start, "cash_end": cash,
            "pension_start": pension_start, "dc_employer": dc_y, "pension_contrib": contrib,
            "pension_return": AX, "pension_withdrawal_gross": AY, "pension_end": pension_end,
            "credit_loan_balance": credit_bal, "jeonse_loan_balance": jeonse_bal,
            "mortgage_balance": mortgage_bal, "debt_total": debt, "locked_deposits": locked,
            "stocks_domestic": stocks, "stock_option_value": stock_value, "car_value": car_value,
            "housing_asset": housing_asset, "insurance_savings": ins_savings,
            "net_worth": cash + locked + stocks + stock_value + car_value + pension_end + housing_asset
                         + ins_savings - debt,
            "cash_identity_gap": cash_start + inflow_total - outflow_total - cash,
            "tax_credit_ref": tax_ref,
            "pension_stop_months": gap_m if y > base_year and not retired else 0,
            "cash_negative_age": age if cash < 0 else None,
            "pension_depleted_age": age if retired and pension_end < 1 else None,
            "retirement_unfunded": max(0.0, out_ret - (inflow_total - V) - V) if retired else 0.0,
            # 노후 필요액 (D-037, 엑셀 v3 BR·BQ): 그해 지출 − 공적연금을 세후 그대로 2059년 초로 할인.
            # 세전 환산(÷(1−세율))은 엑셀 v2 방식 참고값
            "retirement_gap_after_tax": max(0.0, out_ret - yr["public_pension"]) if retired else 0.0,
            "retirement_need_pv": (max(0.0, out_ret - yr["public_pension"])
                                   / index(eco["pension_return"], retire_year, y)) if retired else 0.0,
            "retirement_need_pv_pretax": (max(0.0, out_ret - yr["public_pension"]) / (1 - tax)
                                          / index(eco["pension_return"], retire_year, y)) if retired else 0.0,
            "financial_assets_depleted_age": age if retired and pension_end + cash < 1 else None,
        }
        if v2:
            row.update(pension_dc=acct["dc_p"] + acct["dc_r"], pension_dc_retirement=acct["dc_p"],
                       pension_client=acct["client"], pension_spouse=acct["spouse"],
                       private_pension_tax=AY - V)
        annual.append(row)
        prev_year_sums = {"client_pension_paid": yr["client_pension_paid"],
                          "spouse_pension_paid": yr["spouse_pension_paid"], "rent": rent_paid_y}

        # 불변식 (§10)
        if abs(row["cash_identity_gap"]) > 1e-4:
            checks.append(f"C4 {y}: 현금 항등식 차이 {row['cash_identity_gap']}")
        if abs(pension - pension_end) > 1e-4:
            checks.append(f"C4 {y}: 연금 항등식 차이 {pension - pension_end}")
        for k in ("pension_end", "locked_deposits", "stocks_domestic", "housing_asset", "insurance_savings"):
            if row[k] < -1e-6:
                checks.append(f"C2 {y}: {k} 음수 {row[k]}")

    if abs(opening_nw - (A["deposit_demand"] + A["deposit_a"]["amount"] + A["deposit_b"]["amount"]
                         + A["stocks_domestic"] + A["rent_deposit"] + A["car_value"]
                         + A["insurance_surrender_value"] + A["dc_pension_balance"] - cl["balance"])) > 1e-6:
        checks.append("C1: opening.net_worth 불일치")
    if sum(ins["protection"].values()) + sp["monthly_premium"] != sm["insurance"] \
            or sp["surrender_value"] != A["insurance_surrender_value"]:
        checks.append("C6: 보험료·해약환급금 입력 불일치")
    if exercised and [k for k, _ in stock_log] != ["exercise", "sale"]:
        checks.append(f"C7: 스톡 거래 로그 {stock_log}")
    if loan_rows and abs(loan_rows[-1]["balance"]) > 1e-6:
        checks.append("C5: 신용대출 잔액이 0으로 끝나지 않음")

    result = {
        "engine_version": ENGINE_VERSION,
        "opening": opening,
        "monthly": monthly,
        "annual": annual,
        "metrics": {},
        "checks": checks,
        "loan_schedule": loan_rows,
        "stock": {"exercised": exercised, "lapsed": lapsed, "exercise_year": ex_year if exercised else None,
                  "sale_year": sale_year},
        "emergency_target_base_year": emergency_2026,
        "transactions": transactions,
        "calc_rules": cfg["meta"].get("calc_rules"),
        "assumptions_used": {
            "D1": "연 단위 이벤트 = 1월", "D4": "결혼 후 비상자금 목표 = 기준연도 식을 매월 그 달 지출로",
            "D6": "결혼 후 고객 개인연금 = max(plan, personal_pension_each)",
            "D10": f"저축성 유지안 적립률 = 환급금 ÷ 납입액 = {refund_rate}, 은퇴 전까지 납입",
            "D15": "육아휴직 = 출생 연도 1월부터", "D17": "등록금 3월·9월 반씩",
            "D20": "기준월 포함" if first_month == start_month else "기준월 흐름 0 (기초 잔액 = 기준월 말, D-037)",
            "D22": "신용대출 원 단위 반올림", "D23": "예금 약정 전체 이자",
            "D24": "연금 한 풀", "D25": "세액공제 참고값에 기준월 이전 월세 미포함",
        },
    }
    from model.metrics import compute             # metrics가 cashflow의 도우미를 쓰므로 함수 안에서 불러 순환 방지
    result["metrics"] = compute(result, cfg)
    return result
