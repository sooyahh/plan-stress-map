"""11-07 팀 최종안 대조 (DECISIONS D-041). 기준 문서: docs/팀원설계안/20261107_1948_AFPK_재무설계_최종안.docx

최종안 표·문장에 적힌 값을 엔진(calc_rules: final_2611)이 허용 오차 안에서 다시 내는지 지킨다.
허용 오차: outputs/20261108_엔진_최종안정렬_계획/계획.md 3장.
"""
import pytest

from model.cashflow import simulate
from model.config import list_scenarios, load_scenario

MAN = 10_000


@pytest.fixture(scope="module")
def r02():   # 최종안 문서 = 정상 상환. 02는 D-042로 2027-06 일부상환이 되어 02n으로 대조
    return simulate(load_scenario("02n_normal_repayment")[0])


def ann(r, y):
    return next(a for a in r["annual"] if a["year"] == y)


def mon(r, m):
    return next(x for x in r["monthly"] if x["month"] == m)


def recurring_surplus(r, m):
    x = mon(r, m)
    return (x["client_income"] + x["spouse_income"] - x["living"] - x["rent"] - x["maintenance"] - x["insurance"]
            - x["child_cost"] - x["parent_support"] - x["loan_interest"] - x["loan_principal"] - x["pension_paid"])


def test_no_invariant_violations(r02):
    assert r02["checks"] == []


@pytest.mark.parametrize("name", list_scenarios())
def test_all_current_scenarios_run_clean(name):
    assert simulate(load_scenario(name)[0])["checks"] == []


def test_2026_safety_fund(r02):                       # 3단계 「정상 상환 유지」 행
    m = mon(r02, "2026-12")
    assert m["cash"] == pytest.approx(1_689.16 * MAN, abs=100)
    assert m["emergency_target"] == pytest.approx(1_652.53 * MAN, abs=100)
    assert sum(x["interest"] for x in r02["loan_schedule"]) == pytest.approx(95.19 * MAN, abs=100)


def test_marriage_year(r02):                          # 4단계 결혼 절
    assert ann(r02, 2027)["cash_end"] == pytest.approx(3_817.26 * MAN, abs=100)
    assert mon(r02, "2028-01")["cash"] == pytest.approx(5_951.69 * MAN, abs=100)
    assert ann(r02, 2028)["cash_end"] == pytest.approx(8_744.83 * MAN, abs=500)


def test_jeonse_trade(r02):                           # 2029년 1월 거래일 현금 점검 표
    t = r02["transactions"]["jeonse"]
    assert t["interest"] == pytest.approx(14.44 * MAN, abs=100)
    assert t["cash_after"] == pytest.approx(3_059.27 * MAN, abs=500)
    assert t["need_6m"] == pytest.approx(2_272.94 * MAN, abs=500)
    assert t["surplus"] == pytest.approx(786.33 * MAN, abs=500)


def test_home_trade(r02):                             # 2035년 1월 자가 매입 자금 배분 표
    assert ann(r02, 2034)["cash_end"] == pytest.approx(17_410.78 * MAN, abs=5_000)
    t = r02["transactions"]["home"]
    assert t["interest"] == pytest.approx(28.76 * MAN, abs=100)
    assert t["cash_after"] == pytest.approx(5_101.00 * MAN, abs=5_000)
    assert t["need_6m"] == pytest.approx(3_913.60 * MAN, abs=5_000)
    assert t["surplus"] == pytest.approx(1_187.40 * MAN, abs=5_000)


def test_recurring_surplus_and_income(r02):           # 보험료 재원 절, 자가 매입 절
    assert recurring_surplus(r02, "2033-02") == pytest.approx(106.26 * MAN, abs=500)
    assert recurring_surplus(r02, "2035-02") == pytest.approx(116.15 * MAN, abs=500)
    x = mon(r02, "2035-02")
    assert x["client_income"] + x["spouse_income"] == pytest.approx(808.41 * MAN, abs=500)


def test_pension_accounts_2058(r02):                  # 2059년 초 준비자산 표
    a = ann(r02, 2058)
    assert a["cash_end"] == pytest.approx(41_461 * MAN, abs=MAN)
    assert a["pension_dc"] == pytest.approx(36_625 * MAN, abs=MAN)
    assert a["pension_client"] == pytest.approx(12_876 * MAN, abs=MAN)
    assert a["pension_spouse"] == pytest.approx(11_011 * MAN, abs=MAN)


@pytest.mark.parametrize("year, cash, pension, mortgage", [   # 주요 시점의 현금과 부채 표 (만 원)
    (2035, 6_601, 11_654, 28_220), (2039, 11_099, 17_637, 26_146), (2049, 28_586, 37_078, 18_997),
    (2053, 40_293, 47_044, 15_109), (2054, 41_884, 49_645, 14_023), (2058, 41_461, 60_512, 9_155),
    (2059, 32_943, 62_328, 7_795), (2064, 16_732, 72_255, 0), (2079, 11_654, 76_731, 0),
    (2089, 14_206, 56_332, 0)])
def test_year_end_table(r02, year, cash, pension, mortgage):
    a = ann(r02, year)
    tol = MAN if year <= 2058 else 0.01                  # 은퇴 전 ±1만, 은퇴 후 ±1%
    for got, want in ((a["cash_end"], cash), (a["pension_end"], pension), (a["mortgage_balance"], mortgage)):
        if year <= 2058:
            assert got == pytest.approx(want * MAN, abs=tol)
        else:
            assert got == pytest.approx(want * MAN, rel=tol, abs=MAN)


@pytest.mark.parametrize("name, surplus", [("02a_home_2034", -1_038), ("02c_home_2034_360m", 992)])
def test_alternatives(name, surplus):                 # 대안 비교 표: 거래 직후 안전자금 외 여유 (정상 상환 기준)
    cfg = load_scenario(name)[0]
    cfg["plan"]["loan_prepayment"] = {"amount": 0, "month": None}
    t = simulate(cfg)["transactions"]["home"]
    assert t["month"] == "2034-01" and t["surplus"] == pytest.approx(surplus * MAN, abs=MAN)


def test_prepay_is_one_line_from_document():         # D-042: 02와 문서 기준(02n)은 상환 한 줄만 다름
    _, spec = load_scenario("02n_normal_repayment")
    assert spec["base_scenario"] == "02_base_proposal"
    assert spec["overrides"] == {"plan": {"loan_prepayment": {"amount": 0, "month": None}}}
    assert load_scenario("02_base_proposal")[0]["plan"]["loan_prepayment"] == {"amount": 5_000_000, "month": "2027-06"}
