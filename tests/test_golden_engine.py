"""골든값 테스트 2: 엔진(model/cashflow.py) 월별 행이 기획안 v2 값을 재현하는지 확인 (SPEC v1.0 §11).

model/SPEC.md 1·8·11장의 계약(simulate, monthly 열 이름)을 따른다.
엔진이 없으면 이 파일 전체가 skip 된다.
"""
import copy

import pytest

from model.config import deep_merge, expand_grid, load_scenario
from conftest import legacy_scenario_names


@pytest.fixture(scope="module", autouse=True)
def _legacy(legacy_inputs):          # 엑셀 대조는 최종안 이전 입력 사본으로 (D-041, tests/legacy_v3/)
    yield

cashflow = pytest.importorskip("model.cashflow", reason="엔진 작성 전 (model/SPEC.md 참고)")

ZERO_RATES = ("client_income_growth", "spouse_income_growth", "inflation", "education_inflation",
              "housing_growth", "deposit_return_after_tax", "invest_return_after_tax", "pension_return")


# 기획안 v2 골든값은 10월 1일 잔액 + 10월 흐름(엑셀 v2) 기준 → D-037 이후 base는 10월 말 기준이라 v2 방식으로 덮어씀
V2_FLOW = {"meta": {"base_month_flow": True}}


def static(cfg: dict) -> dict:
    """SPEC §7 정적 모드(검산 전용, DECISIONS D-009): economy 8개 율 + 예금 A·B 금리 + DC 수익률을 모두 0으로."""
    c = copy.deepcopy(cfg)
    for k in ZERO_RATES:
        c["economy"][k] = 0.0
    for d in ("deposit_a", "deposit_b"):
        c["assets"][d]["rate_after_tax"] = 0.0
    c["pension"]["dc_return"] = 0.0
    return c


def row(result: dict, month: str) -> dict:
    return next(r for r in result["monthly"] if r["month"] == month)


def surplus(result: dict, month: str) -> float:
    """기획안의 월 잉여 = 순현금흐름에서 일회성 유입·유출과 추가상환을 뺀 것 (SPEC §11)."""
    r = row(result, month)
    y, m = map(int, month.split("-"))
    prepay = sum(x["prepayment"] for x in result["loan_schedule"]
                 if x["n"] == (y * 12 + m) - (2026 * 12 + 10))
    return r["net_cashflow"] - r["other_inflow"] + r["event_outflow"] + prepay


@pytest.fixture(scope="module")
def base_static():
    # 기획안 v2 골든값(2029-10 완납 등)은 500만 추가상환안 기준 → D-037 이후 다시 기본 제안 02
    return cashflow.simulate(static(deep_merge(load_scenario("02_base_proposal")[0], V2_FLOW)))


def test_opening_net_worth(base_static):
    assert base_static["opening"]["net_worth"] == 76_000_000


def test_first_months_surplus(base_static):                 # 기획안 §6 표: 114.6만 → 130.6만
    assert surplus(base_static, "2026-11") == pytest.approx(1_145_781, abs=2)
    assert surplus(base_static, "2026-12") == pytest.approx(1_145_781, abs=2)
    assert surplus(base_static, "2027-01") == pytest.approx(1_306_060, abs=2)


def test_cash_path_single_account(base_static):             # SPEC §11: 현금 계정 하나 (D-020)
    assert row(base_static, "2026-10")["cash"] == pytest.approx(6_300_000, abs=1)
    assert row(base_static, "2026-11")["cash"] == pytest.approx(11_445_781, abs=1)
    assert row(base_static, "2026-12")["cash"] == pytest.approx(17_591_562, abs=1)


def test_partial_prepayment_realistic_matches_excel():     # 엑셀 v2 시나리오비교 ② / v3 ①
    r = cashflow.simulate(deep_merge(load_scenario("02_base_proposal")[0], V2_FLOW))
    assert row(r, "2026-12")["cash"] == pytest.approx(17_791_562, abs=1)
    assert sum(x["interest"] for x in r["loan_schedule"]) == 502_402
    r = cashflow.simulate(load_scenario("02_base_proposal")[0])                    # 10월 말 기준 = 130만 적음
    assert row(r, "2026-12")["cash"] == pytest.approx(16_491_562, abs=1)


def test_credit_loan_payoff(base_static):                   # 기획안 §5: 2029년 10월 완납
    assert row(base_static, "2026-12")["credit_loan_balance"] == pytest.approx(4_490_291, abs=1)
    assert row(base_static, "2029-10")["credit_loan_balance"] == pytest.approx(0, abs=1)
    assert len(base_static["loan_schedule"]) == 36                       # 2026-11 ~ 2029-10, 이후 신용대출 상환 없음
    assert row(base_static, "2029-11")["loan_principal"] == 0           # 2029-11 이자는 전세대출분


def test_status_quo_current_surplus():                      # 기획안 §3: 현재 잉여 약 99.6만, 연금 0
    r = cashflow.simulate(static(deep_merge(load_scenario("01_status_quo")[0], V2_FLOW)))
    assert surplus(r, "2026-11") == pytest.approx(995_781, abs=2)
    assert row(r, "2026-11")["pension_paid"] == 0


def test_combined_income_at_marriage():                     # 기획안 §7: 2028년 합산 실수령 약 645.4만
    r = row(cashflow.simulate(load_scenario("02_base_proposal")[0]), "2028-01")
    assert r["client_income"] + r["spouse_income"] == pytest.approx(6_453_520, abs=2)


@pytest.mark.parametrize("name", legacy_scenario_names())
def test_no_invariant_violations(name):                     # SPEC §10
    cfg, spec = load_scenario(name)
    for _, c in expand_grid(cfg, spec):
        assert cashflow.simulate(c)["checks"] == []
