"""계획 붕괴 지도 3단계 (DECISIONS D-027): 점검 규칙·한 변수씩 임계값·가장 가까운 붕괴 조건."""
import json

import numpy as np
import pytest

from ai import run_rules
from ai.nearest import bisect_line, distance, gap_profile, interpolate, oat_predict, oat_thresholds, simplify
from ai.rules import fidelity, fit_tree, rule_text, tree_rules
from ai.run_active import Engine
from ai.space import base_point, load_space
from model.config import load_scenario


@pytest.fixture(scope="module")
def space():
    return load_space()


@pytest.fixture(scope="module")
def setup(space):
    cfg = load_scenario("02_base_proposal")[0]
    return Engine(cfg, space, 0, "2027-01"), base_point(space, cfg)


def test_distance_ignores_gap_start_and_scales_by_range(space, setup):
    _, x0 = setup
    assert distance(space, x0, {**x0, "gap_start": "2034-12"}) == 0
    assert distance(space, x0, {**x0, "inflation": 0.04}) == pytest.approx(0.02 / 0.03)


def test_interpolate_rounds_integers(space, setup):
    _, x0 = setup
    x1 = {**x0, "gap_months": 12, "gap_start": "2030-05", "home_price": 1.2}
    m = interpolate(space, x0, x1, 0.5)
    assert m["gap_months"] == 6 and m["gap_start"] == "2030-05" and m["home_price"] == pytest.approx(1.1)


def test_rule_text_and_tree_rules(space):
    assert rule_text({"gap_months": [3.5, None]}, space) == "공백 기간 4개월 이상"
    assert rule_text({"inflation": [None, 0.031]}, space) == "물가 ≤ 3.1%"
    names = list(space)
    rng = np.random.default_rng(0)
    X = rng.uniform(0, 1, (400, len(names)))
    X[:, names.index("inflation")] = rng.uniform(0.01, 0.04, 400)
    fail = X[:, names.index("inflation")] > 0.03
    tree = fit_tree(X, fail, 1, 5, 0)
    rules = tree_rules(tree, names, space)
    assert len(rules) == 2 and rules[0]["predict_fail"] and "물가 >" in rules[0]["text"]
    assert fidelity(tree.predict(X), fail)["accuracy"] == 1.0


def test_oat_real_income_threshold_is_engine_boundary(space, setup):
    engine, x0 = setup
    oat = oat_thresholds(engine, space, x0, 12)
    t = next(r for r in oat if r["variable"] == "real_income_gap" and r["direction"] == "low")
    assert t["threshold"] is not None and -0.011 < t["threshold"] < -0.0095   # 물가 2%에서 약 −1.02%p (D-041 최종안 기준, 이전 −1.22%p)
    assert engine({**x0, "real_income_gap": t["threshold"]})["fail"]
    assert not engine({**x0, "real_income_gap": t["threshold"] + 0.0005})["fail"]
    # 물가와 소득이 함께 움직이므로 물가만으로는 깨지지 않는다 (D-029)
    assert all(r["threshold"] is None for r in oat if r["variable"] == "inflation")
    # 공백이 없는 기본값에서는 재취업 비율이 아무 영향이 없다 (한 변수씩 분석의 한계)
    assert all(r["threshold"] is None for r in oat if r["variable"] == "reemployment_ratio")
    assert oat_predict(oat, [], {**x0, "real_income_gap": -0.02}) and not oat_predict(oat, [], x0)


def test_gap_profile_matches_known_case(space, setup):
    engine, x0 = setup
    prof = {p["gap_start"]: p["min_fail_months"] for p in gap_profile(engine, space, x0)}
    assert prof["2028-01"] == 9                       # D-041 최종안 기준: 2027-01~2028-05 시작이면 9개월부터 전세 이전에서 실패
    assert prof["2028-07"] == 12 and prof["2028-08"] is None     # 결혼 이후 시작이면 12개월 안에서는 안 깨짐
    assert not engine({**x0, "gap_start": "2028-01", "gap_months": 8})["fail"]


def test_bisect_returns_engine_verified_failure(space, setup):
    engine, x0 = setup
    x1 = {**x0, "inflation": 0.04, "real_income_gap": -0.02}
    xb, rb, calls = bisect_line(engine, space, x0, x1, 8)
    assert rb["fail"] and engine(xb)["fail"] and calls >= 8
    assert distance(space, x0, xb) < distance(space, x0, x1)


def test_quick_run_writes_files(tmp_path):
    out = run_rules.run(quick=True, runs_dir=tmp_path, stamp="20260101_000000")
    for name in ("report.md", "fidelity.csv", "rules.json", "oat_thresholds.csv", "gap_profile.csv",
                 "search_compare.csv", "nearest.csv", "summary.json", "meta.json"):
        assert (out / name).exists(), name
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert all(c["engine_calls"] == run_rules.QUICK_NEAREST["verify_budget"] for c in s["search_compare"])
    assert all(n["margin"] < 0 for n in s["nearest"])
    with pytest.raises(FileExistsError):
        run_rules.run(quick=True, runs_dir=tmp_path, stamp="20260101_000000")


def test_simplify_drops_needless_changes(space, setup):
    engine, x0 = setup
    x = {**x0, "real_income_gap": -0.02, "home_price": 1.001, "gap_extra_spending": 10_000}
    xs, r, _ = simplify(engine, space, x0, x)
    assert r["fail"] and xs["real_income_gap"] == -0.02
    assert xs["home_price"] == x0["home_price"] and xs["gap_extra_spending"] == x0["gap_extra_spending"]
