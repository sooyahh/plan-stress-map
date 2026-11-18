"""결과 지표 ↔ 엑셀 `출력` A·B·C표 대조 (엔진작성계획 4단계, 02 기본 제안, ±1원).

v3(지금 base, D-037)와 v2(v2 입력을 덮어쓴 02)를 모두 검사한다. v2의 노후 행(20·21·33·47)은 세전 방식 참고값과 비교.

엑셀 표시 문자열("부족 없음", "95세까지 유지" 등)은 엔진의 None·bool·코드값과 짝지어 비교한다.
D-018 지표(D)는 엑셀에 없어 값의 성질만 검사한다.
"""
import json
from pathlib import Path

import pytest

from model.cashflow import simulate
from test_engine_vs_excel import base_cfg


@pytest.fixture(scope="module", autouse=True)
def _legacy(legacy_inputs):          # 엑셀 대조는 최종안 이전 입력 사본으로 (D-041, tests/legacy_v3/)
    yield

FIX = Path(__file__).resolve().parent / "fixtures"
TOL = 1.0
# 모델 시작 전 월세 × 15% (SPEC D25, test_engine_vs_excel KNOWN): v2 1~9월 450만, v3 1~10월 500만
D25_TAX_GAP = {"v2": 675_000, "v3": 750_000}
PRETAX = {"v2": "_pretax_ref", "v3": ""}       # v2 노후 행은 세전 방식 참고값과 비교


@pytest.fixture(scope="module", params=("v2", "v3"))
def ver(request):
    return request.param


@pytest.fixture(scope="module")
def m(ver):
    return simulate(base_cfg(ver))["metrics"]


@pytest.fixture(scope="module")
def out(ver):
    return json.loads((FIX / f"excel_{ver}_output.json").read_text(encoding="utf-8"))


def excel(out, section, row):
    return next(r["B"] for r in out[section] if r["row"] == row)


def test_A_core(m, out, ver):
    A = m["A"]
    assert A["credit_loan_payoff_month"] == excel(out, "A_core", 9)
    assert A["credit_loan_total_interest"] == excel(out, "A_core", 10)
    assert A["cash_end_base_year"] == pytest.approx(excel(out, "A_core", 11), abs=TOL)
    assert excel(out, "A_core", 12) == f"충족 (여유 {A['emergency_surplus_base_year']:,.0f}원)"
    assert A["min_cash_end"] == pytest.approx(excel(out, "A_core", 13), abs=TOL)
    assert A["min_cash_end_year"] == excel(out, "A_core", 14)
    assert A["cash_negative_first_age"] is None and excel(out, "A_core", 15) == "부족 없음"
    assert A["jeonse_shortfall"] == pytest.approx(excel(out, "A_core", 16), abs=TOL)
    assert A["home_shortfall"] == pytest.approx(excel(out, "A_core", 17), abs=TOL)
    debts = [float(x.replace(",", "")) for x in excel(out, "A_core", 18).split(" / ")]
    assert [A["debt_base_year_end"], A["debt_jeonse_year_end"], A["debt_home_year_end"]] == \
           pytest.approx(debts, abs=TOL)
    assert A["pension_contributions_maintained"] and excel(out, "A_core", 19) == "유지(중단 없음)"
    assert A["retirement_ready_funds" + PRETAX[ver]] == pytest.approx(excel(out, "A_core", 20), abs=TOL)
    assert A["retirement_shortfall" + PRETAX[ver]] == pytest.approx(excel(out, "A_core", 21), abs=TOL)
    assert A["stock_option"] == {"status": "not_purchased"} and excel(out, "A_core", 22) == "미구매"
    assert excel(out, "A_core", 23) - A["tax_credit_ref_total"] == pytest.approx(D25_TAX_GAP[ver], abs=TOL)


def test_B_retirement(m, out, ver):
    B = m["B"]
    pairs = {28: "pension_before_retirement", 29: "cash_before_retirement", 30: "first_year_retirement_living",
             31: "first_year_public_pension", 32: "first_year_pension_withdrawal_net",
             33: "retirement_need" + PRETAX[ver],
             35: "retirement_unfunded_total", 36: "final_cash", 37: "final_net_worth"}
    for row, key in pairs.items():
        assert B[key] == pytest.approx(excel(out, "B_retirement", row), abs=TOL), key
    assert excel(out, "B_retirement", 27) == f"{B['retire_year']}년 ({B['retire_age']}세)"
    assert B["pension_depleted_age"] is None and excel(out, "B_retirement", 34) == "95세까지 유지"
    assert B["verdict"] == "cash_and_pension_last" and excel(out, "B_retirement", 38) == "95세까지 현금·연금 유지"
    if ver == "v3":
        assert B["financial_assets_depleted_age"] is None and excel(out, "B_retirement", 39) == "95세까지 유지"


ROWS = {42: "credit_loan", 43: "emergency", 44: "marriage", 45: "jeonse", 46: "home",
        47: "retirement", 48: "tuition_child1"}


@pytest.mark.parametrize("row,key", ROWS.items())
def test_C_goal_shortfall(m, out, ver, row, key):
    ex = next(r for r in out["C_goal_shortfall"] if r["row"] == row)
    en = m["C"][key]
    if key == "retirement" and ver == "v2":                # v2 = 세전 방식
        en = {"year": en["year"], "need": m["B"]["retirement_need_pretax_ref"], "linked_funds": 0.0,
              "own_funds_needed": m["B"]["retirement_need_pretax_ref"],
              "available": m["A"]["retirement_ready_funds_pretax_ref"],
              "shortfall": m["A"]["retirement_shortfall_pretax_ref"]}
    assert en["year"] == ex["year"]
    for k in ("need", "linked_funds", "own_funds_needed", "available", "shortfall"):
        assert en[k] == pytest.approx(ex[k], abs=TOL), k


def test_C_stock_not_applicable(m, out):
    ex = next(r for r in out["C_goal_shortfall"] if r["row"] == 49)
    assert m["C"]["stock_exercise"] is None and ex["judgement"] == "해당 없음"


def test_D_emergency_after_move(m):
    """D-018: 이전 직후 부족액은 목표 − 현금(0 이상), 회복 월은 이전 월 이후."""
    for key in ("jeonse", "home"):
        d = m["D"][key]
        assert d["emergency_gap_after_move"] == pytest.approx(max(0.0, d["emergency_target"] - d["cash"]))
        assert d["emergency_restored_month"] >= d["month"]
