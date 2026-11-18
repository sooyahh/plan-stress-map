"""엔진 ↔ 엑셀 대조 (엔진작성계획 3·5단계: 모든 연도·열, 시나리오비교 14열 ±1원).

정답값은 tests/fixtures/excel_<판>_*.json (tools/extract_excel_v2.py). 의도된 차이는 KNOWN에 이유와 함께 적는다.
- v3 (2026-11-03, 지금 base): 10월 말 기준·500만 일부상환·전세대출 1.65억·노후 세후 [D-037]
- v2 (2026-10-26): 같은 엔진에 v2 입력(10월 흐름 반영·1.5억·12월 전액상환)을 덮어써 재현. 엔진이 두 판을 모두
  재현한다는 것이 v2→v3 변경이 위 입력 3개와 노후 지표 기준뿐이라는 근거
"""
import json
from pathlib import Path

import pytest

from model.cashflow import index, simulate
from model.config import deep_merge, load_scenario


@pytest.fixture(scope="module", autouse=True)
def _legacy(legacy_inputs):          # 엑셀 대조는 최종안 이전 입력 사본으로 (D-041, tests/legacy_v3/)
    yield

FIX = Path(__file__).resolve().parent / "fixtures"
TOL = 1.0                                              # 원
VERSIONS = ("v2", "v3")

# 엑셀 v2 입력 (D-037 이전 base·02)
V2_BASE = {"meta": {"base_month_flow": True},
           "life_events": {"jeonse": {"loan": 150_000_000, "own_funds": 90_000_000}}}
V2_FULL = deep_merge(V2_BASE, {"plan": {"loan_prepayment": {"amount": "all"}}})

# (열, 연도): 이유 — SPEC §14.2
KNOWN = {
    "v2": {("tax_credit_ref", 2027): "D25: 엑셀은 2026년 1~9월 기납부 월세 450만 포함, base에 키 없음"},
    "v3": {("tax_credit_ref", 2027): "D25: 엑셀은 모델 시작 전 월세 500만(1~9월 + 10월) 포함, base에 키 없음"},
}
AGE_COLS = {"cash_negative_age", "pension_depleted_age", "financial_assets_depleted_age"}  # 엑셀은 해당 없음 = 999
# v2의 BQ(세전 환산 필요액)는 엔진에서 이름이 바뀜
RENAME = {"v2": {"retirement_need_pv": "retirement_need_pv_pretax"}, "v3": {}}


def load(ver, name):
    return json.loads((FIX / f"excel_{ver}_{name}.json").read_text(encoding="utf-8"))


def base_cfg(ver):
    cfg = load_scenario("02_base_proposal")[0]
    return deep_merge(cfg, V2_FULL) if ver == "v2" else cfg


@pytest.fixture(scope="module", params=VERSIONS)
def case(request):
    ver = request.param
    return ver, simulate(base_cfg(ver))


def _annual_pairs(ver):
    fx = load(ver, "annual")
    cols = [k for k in fx["columns"].values() if k != "events"]
    return fx["rows"], cols


def test_annual_all_columns_within_1_won(case):
    ver, base = case
    rows, cols = _annual_pairs(ver)
    assert [r["year"] for r in base["annual"]] == [r["year"] for r in rows]
    bad = []
    for ex, en in zip(rows, base["annual"]):
        for k in cols:
            if (k, ex["year"]) in KNOWN[ver]:
                continue
            ek = RENAME[ver].get(k, k)
            if k in AGE_COLS:
                if (None if ex[k] == 999 else ex[k]) != en[ek]:
                    bad.append((ex["year"], k, ex[k], en[ek]))
            elif abs((ex[k] or 0) - en[ek]) > TOL:
                bad.append((ex["year"], k, ex[k], en[ek]))
    assert bad == []


def test_known_differences_still_differ(case):
    """KNOWN 항목이 고쳐지면(차이가 사라지면) 목록에서 지우도록 알린다."""
    ver, base = case
    rows, _ = _annual_pairs(ver)
    by_year = {r["year"]: r for r in rows}
    eng = {r["year"]: r for r in base["annual"]}
    for (k, y) in KNOWN[ver]:
        assert abs(by_year[y][k] - eng[y][k]) > TOL, (k, y)


def test_monthly_2026_cash(case):
    ver, base = case
    m = {r["month"]: r for r in base["monthly"]}
    if ver == "v2":
        assert [round(m[x]["cash"]) for x in ("2026-10", "2026-11", "2026-12")] == [6_300_000, 11_445_781, 13_301_271]
        assert base["emergency_target_base_year"] == pytest.approx(12_900_000, abs=TOL)
    else:
        assert "2026-10" not in m                                         # 10월 = 기준월(흐름 0)
        assert [round(m[x]["cash"]) for x in ("2026-11", "2026-12")] == [10_145_781, 16_491_562]
        assert base["emergency_target_base_year"] == pytest.approx(13_763_640, abs=TOL)


def test_debt_schedule(case):
    ver, base = case
    eng = {r["year"]: r for r in base["annual"]}
    for ex in load(ver, "debt")["rows"]:
        e = eng[ex["year"]]
        assert e["credit_loan_balance"] == pytest.approx(ex["credit_balance"], abs=TOL)
        assert e["jeonse_loan_balance"] == pytest.approx(ex["jeonse_balance"], abs=TOL)
        assert e["mortgage_balance"] == pytest.approx(ex["mortgage_balance"], abs=TOL)


def test_credit_loan_monthly_matches_excel(case):
    ver, base = case
    fx = [r for r in load(ver, "loan_monthly")["rows"] if r["n"] >= 1 and r["balance_start"] > 0]
    assert len(fx) == len(base["loan_schedule"])
    for ex, en in zip(fx, base["loan_schedule"]):
        assert (en["interest"], en["principal"], en["prepayment"], en["balance"]) == \
               (ex["interest"], ex["principal"], ex["prepayment"], ex["balance_end"])


# ---------- 5단계: 엑셀 시나리오비교 14열 (엔진작성계획 6장 대응표) ----------
# 엑셀 값은 담당자가 붙여 넣은 정수 스냅샷이라 ±1원으로 비교한다.

STRUCTURAL = {   # 엑셀 구조검산=1: 예금·현금·주식·연금 수익률 0 (주택 평가 상승률은 아래 KNOWN_SCENARIO)
    "economy": {"deposit_return_after_tax": 0.0, "invest_return_after_tax": 0.0, "pension_return": 0.0},
    "pension": {"dc_return": 0.0},
    "assets": {"deposit_a": {"rate_after_tax": 0.0}, "deposit_b": {"rate_after_tax": 0.0}},
}

# 엑셀 열: (저장소 시나리오, 덮어쓰기, 메모). D-024로 시나리오 파일을 엑셀 구성에 맞춤 (v3 기준)
SCENARIO_MAP = {
    "B": ("02_base_proposal", {}, "① 기본 (500만 일부상환)"),
    "C": ("03b_full_prepayment", {}, "② 전액상환 비교"),
    "D": ("05a_leave_unpaid", {}, "③ 휴직"),
    "E": ("05b_quit_reemploy", {}, "④ 퇴사→이직"),
    "F": ("05c_early_retire_reemploy", {}, "⑤"),
    "G": ("04b_stock_sale_2032", {}, "⑥"),
    "H": ("05d_quit_with_stock", {}, "⑦ 권리 소멸"),
    "I": ("05e_leave_with_stock", {}, "⑧"),
    "J": ("06a_second_child", {}, "⑨"),
    "K": ("06b_education_plus30", {}, "⑩"),
    "L": ("03c_pension_300k", {}, "⑪ 부부 30만"),
    "M": ("07_no_public_pension", {}, "⑫"),
    "N": ("02_base_proposal", STRUCTURAL, "⑬ 구조검산 (검산 모드라 시나리오 파일 없음)"),
    "O": ("05f_early_retire_no_income", {}, "⑭ 조기은퇴 소득 없음 = 120개월 공백"),
}


def scenario_cfg(ver, col):
    """v2 표는 기본이 전액상환이고 ②가 500만 일부상환이었다 → v2 입력으로 덮어써 재현."""
    name, override, _ = SCENARIO_MAP[col]
    cfg = deep_merge(load_scenario(name)[0], override)
    if ver == "v2":
        cfg = deep_merge(cfg, V2_BASE if col == "C" else V2_FULL)
        if col == "C":
            cfg = deep_merge(cfg, {"plan": {"loan_prepayment": {"amount": 5_000_000}}})
    return cfg


def _final_financial(r):
    last = r["annual"][-1]
    return last["cash_end"] + last["pension_end"]


# 시나리오비교 행 → 엔진 값 (판마다 행 구성이 다름)
_COMMON = {
    6: lambda r: r["metrics"]["A"]["cash_end_base_year"],
    9: lambda r: r["metrics"]["A"]["credit_loan_total_interest"],
    10: lambda r: r["metrics"]["A"]["min_cash_end"],
    11: lambda r: r["metrics"]["A"]["min_cash_end_year"],
    12: lambda r: next(a for a in r["annual"] if a["year"] == 2028)["client_income"],
    13: lambda r: sum(a["gap_extra_cost"] for a in r["annual"]),
    14: lambda r: r["metrics"]["A"]["jeonse_shortfall"],
    15: lambda r: r["metrics"]["A"]["home_shortfall"],
    22: lambda r: r["metrics"]["B"]["final_net_worth"],
}
SCENARIO_ROWS = {
    "v2": {**_COMMON,
           19: lambda r: r["metrics"]["A"]["retirement_ready_funds_pretax_ref"],
           20: lambda r: r["metrics"]["A"]["retirement_shortfall_pretax_ref"]},
    "v3": {**_COMMON,
           19: lambda r: r["metrics"]["A"]["retirement_ready_funds"],
           20: lambda r: r["metrics"]["A"]["retirement_shortfall"],
           26: lambda r: r["metrics"]["B"]["retirement_need"],
           27: lambda r: r["metrics"]["A"]["jeonse_move_safety_surplus"],
           28: lambda r: r["metrics"]["A"]["home_move_safety_surplus"],
           29: _final_financial},
}

# 의도된 차이 — SPEC §14.2
KNOWN_SCENARIO = {
    ("N", 22): "⑬ 엑셀 구조검산은 주택 매입가에는 상승률을 쓰고 매입 후 평가 상승률만 0. base는 housing_growth 하나",
}


def _age(v):
    return None if v == "95세까지 유지" else v


@pytest.fixture(scope="module")
def snaps():
    out = {}
    for ver in VERSIONS:
        fx = load(ver, "scenarios")
        out[ver] = {"cols": {s["col"]: s for s in fx["scenarios"]}, "rows": {m["row"]: m for m in fx["metrics"]}}
    return out


@pytest.mark.parametrize("ver", VERSIONS)
def test_scenario_map_covers_all_excel_columns(ver, snaps):
    assert set(SCENARIO_MAP) == set(snaps[ver]["cols"])


@pytest.mark.parametrize("ver", VERSIONS)
@pytest.mark.parametrize("col", sorted(SCENARIO_MAP))
def test_scenario_snapshot(ver, col, snaps):
    r = simulate(scenario_cfg(ver, col))
    assert r["checks"] == []
    rows = snaps[ver]["rows"]
    bad = []
    for row, f in SCENARIO_ROWS[ver].items():
        if (col, row) in KNOWN_SCENARIO:
            continue
        ex = rows[row]["values"][col]
        if abs(ex - f(r)) > TOL:
            bad.append((row, rows[row]["label"], ex, f(r)))
    assert bad == []
    m = r["metrics"]
    assert m["B"]["pension_depleted_age"] == _age(rows[21]["values"][col])
    stop = rows[17]["values"][col]
    assert m["A"]["pension_stop_months"] == (0 if stop == "유지(중단 없음)" else int(stop.split()[1].rstrip("개월")))
    stock = rows[18]["values"][col]
    expected = ("not_purchased" if stock == "미구매" else "lapsed" if stock.startswith("권리 소멸")
                else "exercised")
    assert m["A"]["stock_option"]["status"] == expected
    assert rows[25]["values"][col] == 0                               # 엑셀 현금 항등식
    if ver == "v3":
        assert m["B"]["financial_assets_depleted_age"] == _age(rows[24]["values"][col])


@pytest.mark.parametrize("ver", VERSIONS)
def test_structural_net_worth_gap_is_house_valuation(ver, snaps):
    """⑬ 순자산 차이 = 매입 후 주택 평가 상승분 (엑셀은 0%, 엔진은 housing_growth)."""
    r = simulate(scenario_cfg(ver, "N"))
    cfg = load_scenario("02_base_proposal")[0]
    hp, eco = cfg["life_events"]["home_purchase"], cfg["economy"]
    price = hp["price_present_value"] * index(eco["housing_growth"], 2026, hp["year"])
    gap = price * (index(eco["housing_growth"], hp["year"], 2089) - 1)
    ex = snaps[ver]["rows"][22]["values"]["N"]
    assert r["metrics"]["B"]["final_net_worth"] - ex == pytest.approx(gap, abs=TOL)


# ---------- v3 「확인_1103」 표 (설계 담당 요청 ①~④) ----------

def _check(label):
    rows = load("v3", "check_1103")["rows"]
    return next(r for r in rows if r["label"] == label)


def test_check_1103_matches_engine():
    base = simulate(load_scenario("02_base_proposal")[0])
    full = simulate(load_scenario("03b_full_prepayment")[0])
    A, B = base["metrics"]["A"], base["metrics"]["B"]
    nov = next(r for r in base["monthly"] if r["month"] == "2026-11")
    assert nov["cash"] == pytest.approx(_check("11월 말 현금")["B"], abs=TOL)                       # ①
    sur = _check("비상자금 여유(+)/부족(−)")                                                          # ②
    assert full["metrics"]["A"]["emergency_surplus_base_year"] == pytest.approx(sur["B"], abs=TOL)
    assert A["emergency_surplus_base_year"] == pytest.approx(sur["C"], abs=TOL)
    assert A["jeonse_move_safety_surplus"] == pytest.approx(_check("여유(+)/부족(−)")["F"], abs=TOL)   # ③
    assert A["home_move_safety_surplus"] == pytest.approx(_check("거래일 안전자금 여유(+)/부족(−)")["B"], abs=TOL)
    assert A["retirement_ready_funds"] == pytest.approx(_check("준비자금 합계(세후, 2059년 초)")["B"], abs=TOL)  # ④
    assert B["retirement_need"] == pytest.approx(_check("필요 노후자금(세후, 2059년 초)")["B"], abs=TOL)
    assert B["retirement_need_pretax_ref"] == pytest.approx(
        _check("참고: 10/26 방식 필요액(부족분 전액 세전 환산)")["B"], abs=TOL)
    assert A["retirement_ready_funds_pretax_ref"] == pytest.approx(
        _check("참고: 10/26 방식 준비자금(연금 세전+현금)")["B"], abs=TOL)
