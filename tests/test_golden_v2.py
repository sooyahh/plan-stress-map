"""골든값 테스트 1: 기획안 v2에 적힌 숫자를 base.yaml + loan.py에서 다시 계산해 대조한다.

엔진(model/cashflow.py) 없이 지금 검증 가능한 것들. 엔진용 골든값은 test_golden_engine.py.
기대값은 docs/기획안/v2_2차회의검토안.md 의 문구 그대로다 (장 번호를 주석에 표기).
실패하면 base.yaml · 기획안 · loan.py 중 무엇이 틀렸는지 확인하고 ai_log 표3에 기록한다.
"""
import pytest

from conftest import LEGACY_BASE as ASSUMPTIONS   # 최종안 이전 입력 사본 (D-041)
from model.config import load_yaml
from model.loan import annuity_payment, schedule

CFG = load_yaml(ASSUMPTIONS)
A = CFG["assets"]
SPEND = CFG["spending_monthly"]
LOAN = CFG["liabilities"]["credit_loan"]


def man(won: float) -> float:
    """원 → 만 원, 소수 첫째 자리 (기획안 표기 '약 99.6만 원')."""
    return round(won / 10_000, 1)


def pmt() -> float:
    return annuity_payment(LOAN["balance"], LOAN["annual_rate"], LOAN["remaining_months"])


# ---- base.yaml 내부 일관성 (같은 값이 두 곳에 있는 항목의 불일치를 잡는다) ----

def test_monthly_spending_total():                                   # §3
    assert sum(SPEND.values()) == 2_500_000


def test_insurance_split_matches_spending():                         # §4
    ins = CFG["insurance"]
    protection = sum(ins["protection"].values())
    assert protection == 150_000
    assert protection + ins["savings_policy"]["monthly_premium"] == SPEND["insurance"] == 500_000


def test_surrender_value_single_value():                             # §4: 400만, 두 곳에 있음
    assert CFG["insurance"]["savings_policy"]["surrender_value"] == A["insurance_surrender_value"] == 4_000_000


def test_cash_and_deposits_total():                                  # §3: 예·적금 2,500만
    assert A["deposit_demand"] + A["deposit_a"]["amount"] + A["deposit_b"]["amount"] == 25_000_000


def test_net_worth():                                                # §3: 총자산 8,600 / 부채 1,000 / 순자산 7,600
    total = (A["deposit_demand"] + A["deposit_a"]["amount"] + A["deposit_b"]["amount"]
             + A["stocks_domestic"] + A["rent_deposit"] + A["car_value"]
             + A["insurance_surrender_value"] + A["dc_pension_balance"])
    assert total == 86_000_000                                       # 스톡옵션 제외
    assert total - LOAN["balance"] == 76_000_000


def test_client_age():
    assert 2026 - CFG["client"]["birth_year"] == CFG["client"]["age_at_start"] == 32


def test_life_event_ages():                                          # §3: 34세 결혼, 35세 전세, 36세 출산, 40세 자가
    by = CFG["client"]["birth_year"]
    le = CFG["life_events"]
    assert le["marriage"]["year"] - by == 34
    assert le["jeonse"]["year"] - by == 35
    assert le["child"]["birth_years"][0] - by == 36
    assert le["home_purchase"]["year"] - by == 40
    assert by + CFG["client"]["retirement_age"] == 2059


# ---- §3~§6 현금흐름 표 (정적: 성장률 0, 한 달치 산술) ----

def test_monthly_loan_payment():                                     # §5: 약 30.4만
    assert man(pmt()) == 30.4


def test_current_surplus():                                          # §3: 현재 잉여 약 99.6만
    surplus = CFG["income"]["client_net_monthly"] - sum(SPEND.values()) - pmt()
    assert man(surplus) == 99.6


def test_surplus_after_cancel_and_pension():                         # §6 표
    income = CFG["income"]["client_net_monthly"]
    living = sum(SPEND.values()) - CFG["insurance"]["savings_policy"]["monthly_premium"]
    assert living == 2_150_000
    pension = 200_000
    nov_dec = income - living - pmt() - pension
    assert man(nov_dec) == 114.6
    after = schedule(LOAN["balance"], LOAN["annual_rate"], LOAN["remaining_months"],
                     prepay_amount=5_000_000, prepay_after=2)
    jan_pmt = after[2]["payment"]
    assert man(jan_pmt) == 14.4
    assert man(income - living - jan_pmt - pension) == 130.6


def test_savings_policy_cancel_three_years():                        # §4: 3년 단순 납입 여력 1,260만
    assert CFG["insurance"]["savings_policy"]["monthly_premium"] * 36 == 12_600_000


def test_emergency_fund_build_up():                                  # §5: 900만 → 1,400만 (500만 상환안 = 03b)
    sv = A["insurance_surrender_value"]
    immediate = A["deposit_demand"] + sv
    assert immediate == 9_000_000
    a_left = A["deposit_a"]["amount"] - 5_000_000                   # 예금 A 만기 후 500만 상환
    assert immediate + a_left == 14_000_000                         # D-017 이후 base 목표는 자동(0), 이 값은 03b 기준


def test_emergency_fund_target_auto_full_payoff():                   # D-017: 엑셀 월별CF_2026말 ⑨ 12,900,000
    """전액 상환(02)이면 다음 달 대출 상환 0 → (생활비 140 + 월세 50 + 관리비 10 + 보장성 15)만 × 6."""
    assert CFG["plan"]["emergency_fund_target"] == 0                # 0 = 자동 계산
    monthly = sum(SPEND.values()) - CFG["insurance"]["savings_policy"]["monthly_premium"]   # 저축성 해지 후
    assert monthly == 2_150_000
    next_loan_payment = 0
    assert (monthly + next_loan_payment) * CFG["plan"]["emergency_fund_months"] == 12_900_000


def test_emergency_fund_basis_known_discrepancy():
    """§6 문구 '현재 지출+상환 229.4만의 6개월분'은 현재 기준이 아니라 2027-01 이후 기준.
    (ai_log 표3 #2). 목표액 1,400만의 근거는 아래 두 값 중 앞의 것이다 — 회의에서 확정할 것."""
    after_jan = 2_150_000 + schedule(10_000_000, 0.06, 36, 5_000_000, 2)[2]["payment"]
    assert man(after_jan) == 229.4
    assert round(6 * after_jan, -5) == 13_800_000      # 1,376만 ≈ 1,400만으로 반올림 제안
    current_basis = 6 * (sum(SPEND.values()) + pmt())
    assert int(current_basis // 10_000) == 1_682       # 현재 기준 6개월분 약 1,682.5만 (ai_log 표3은 내림 표기)


def test_loan_final_month():                                         # §5: 2029년 10월 완납
    rows = schedule(LOAN["balance"], LOAN["annual_rate"], LOAN["remaining_months"],
                    prepay_amount=5_000_000, prepay_after=2)
    y, m = map(int, CFG["meta"]["start"].split("-"))
    idx = (y * 12 + m - 1) + len(rows)
    assert (idx // 12, idx % 12 + 1) == (2029, 10)


# ---- §7 결혼 이후 ----

def test_combined_net_income_2028():                                 # §7: 합산 실수령 월 약 645.4만
    client_2028 = CFG["income"]["client_net_monthly"] * (1 + CFG["economy"]["client_income_growth"]) ** 2
    total = client_2028 + CFG["life_events"]["spouse"]["net_monthly_at_marriage"]
    assert man(total) == 645.4


def test_jeonse_funding_split():                                     # §7: 2.4억 = 자기자금 9,000만 + 대출 1.5억
    j = CFG["life_events"]["jeonse"]
    assert j["own_funds"] + j["loan"] == j["deposit"] == 240_000_000


def test_jeonse_interest_only_payment():                             # §7: 연 4.5% 이자만
    j = CFG["life_events"]["jeonse"]
    assert 150_000_000 * j["loan_rate"] / 12 == 562_500             # 기획안 v2 대출 1.5억
    assert j["loan"] * j["loan_rate"] / 12 == 618_750               # D-037 이후 base 1.65억 (엑셀 v3)
    assert j["deposit"] - j["loan"] == j["own_funds"]


def test_post_marriage_spending_breakdown():                         # §7 + D-016: 320만 = 주거 60만 + 보장성 30만 + 기타 230만
    p = CFG["post_marriage"]
    assert p["rent_monthly"] == SPEND["rent"]                       # 기획안 "기존 주거비" = 현재 월세
    assert p["maintenance_monthly"] == SPEND["maintenance"]         #                      + 현재 관리비
    assert p["protection_insurance_monthly"] == 300_000             # 부부 보장성보험 30만
    housing = p["rent_monthly"] + p["maintenance_monthly"]
    assert housing == 600_000
    assert p["household_spending_monthly"] - housing - p["protection_insurance_monthly"] == 2_300_000   # 기타 생활비


def test_post_marriage_pension_total():                              # §7: 부부 각 20만, 합계 40만
    assert CFG["post_marriage"]["personal_pension_each"] * 2 == 400_000


def test_dc_employer_contribution():                                 # §7: 연 임금총액의 1/12
    annual = CFG["income"]["client_gross_annual"] * CFG["pension"]["dc_employer_rate"]
    assert round(annual) == 4_666_667                                # 정확히 1/12 [D-022] (이전 0.0833333 근사는 4,666,665)
    assert round(annual / 12) == 388_889


# ---- §8 자녀 ----

@pytest.mark.parametrize("age,total", [(0, 600_000), (7, 800_000), (13, 1_000_000), (16, 1_200_000), (19, 500_000)])
def test_child_monthly_totals(age, total):                           # §8: 영유아 60 / 초등 80 / 중등 100 / 고등 120 / 대학생 생활비 50
    row = next(r for r in CFG["child_costs_monthly"] if r["ages"][0] <= age <= r["ages"][1])
    assert row["living"] + row["education"] == total


def test_child_stage_coverage():                                     # 0~22세 빈틈·겹침 없음
    ages = []
    for r in CFG["child_costs_monthly"]:
        ages += list(range(r["ages"][0], r["ages"][1] + 1))
    assert ages == list(range(0, 23))


def test_tuition_total():                                            # §8: 4년 총 3,200만
    univ = CFG["child_costs_monthly"][-1]
    assert univ["tuition_annual"] * (univ["ages"][1] - univ["ages"][0] + 1) == 32_000_000


# ---- §9 스톡옵션 ----

def test_stock_option_exercise_gain_and_cost():
    s = CFG["stock_option"]
    assert (s["fmv_at_exercise"] - s["strike"]) * s["shares"] == 20_000_000      # 행사이익 2,000만
    assert s["strike"] * 2_000 == 20_000_000 and s["strike"] * 1_000 == 10_000_000   # 구매비 2,000만 / 1,000만
    assert s["shares"] % s["lot_size"] == 0


def test_stock_option_sale_proceeds():
    s = CFG["stock_option"]
    gross = s["sale_price"] * 2_000
    assert gross == 60_000_000
    assert gross * s["transaction_cost_rate"] == 300_000                            # 거래비용 0.5%
    assert gross - gross * s["transaction_cost_rate"] == 59_700_000


def test_stock_option_exercise_month_in_window_and_before_sale():
    """D-010: 행사 월은 행사 가능 기간 안, 판매일(sale_year 12월)은 행사 월 이후. 판매 연도는 기간 밖이어도 됨."""
    s = CFG["stock_option"]
    first, last = s["exercise_window"]
    assert first <= s["exercise_month"] <= last        # 'YYYY-MM' 문자열은 사전순 = 시간순
    assert f"{s['sale_year']}-12" >= s["exercise_month"]
