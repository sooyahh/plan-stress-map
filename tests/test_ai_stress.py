"""계획 붕괴 지도 1단계 (DECISIONS D-025): 변수 공간·라벨·무작위 기준선 실행. runs/는 건드리지 않는다."""
import copy
import csv
import json

import pytest

from ai import run_stress
from ai.labels import label
from ai.space import apply, base_point, check_paths, features, load_space, random_sample
from model.cashflow import ym
from model.config import ConfigError, get_path, load_scenario


@pytest.fixture(scope="module")
def space():
    return load_space()


@pytest.fixture(scope="module")
def cfg02():
    return load_scenario("02_base_proposal")[0]


def test_space_paths_exist_in_all_plans(space):
    assert len(space) == 8
    for p in ("01_status_quo", "02_base_proposal", "03c_pension_300k"):
        check_paths(space, load_scenario(p)[0])


def test_space_rejects_bad_range(tmp_path):
    bad = tmp_path / "s.yaml"
    bad.write_text("variables:\n  x: {path: economy.inflation, kind: float, low: 0.04, high: 0.01, source: t}\n",
                   encoding="utf-8")
    with pytest.raises(ConfigError):
        load_space(bad)
    bad.write_text("variables:\n  x: {path: economy.inflation, kind: float, low: 0.01, high: 0.04}\n",
                   encoding="utf-8")
    with pytest.raises(ConfigError, match="source"):
        load_space(bad)


def test_random_sample_reproducible_and_in_range(space):
    a, b = random_sample(space, 300, 7), random_sample(space, 300, 7)
    assert a == b and a != random_sample(space, 300, 8)
    for x in a:
        for n, v in space.items():
            if v["kind"] == "month":
                assert ym(v["low"]) <= ym(x[n]) <= ym(v["high"])
            else:
                assert v["low"] <= x[n] <= v["high"]
                if v["kind"] in ("int", "won"):
                    assert isinstance(x[n], int)
        assert len(features(space, x)) == len(space)


def test_apply_does_not_touch_original(space, cfg02):
    before = copy.deepcopy(cfg02)
    x = random_sample(space, 1, 1)[0]
    c = apply(cfg02, space, x)
    assert cfg02 == before
    assert get_path(c, "economy.inflation") == x["inflation"]


def test_no_shock_point_matches_plain_scenario(space, cfg02):
    plain = label(cfg02)
    assert label(apply(cfg02, space, base_point(space, cfg02))) == plain
    assert plain["min_cash"] == pytest.approx(5_845_781) and not plain["fail"] and plain["checks"] == 0   # 2026-11 말 584.58만 (D-041 최종안)


def test_known_case_plans_differ(space, cfg02):
    """최종안 대안 A·B·C가 같은 조건에서 갈리는 예 (D-041). 집값 변수는 각 안의 예산 대비 비율이라
    C(3.6억)의 예산이 표본으로 덮이지 않는다."""
    x = base_point(space, cfg02)
    ra = lambda name, d: label(apply(load_scenario(name)[0], space, {**x, **d}))
    # 집값 상승 연 4%: 2034년에 4억을 사는 A만 매입 달에 깨짐
    a = ra("02a_home_2034", {"housing_growth": 0.04})
    assert a["fail"] and a["fail_type"] == "home" and a["first_fail_month"] == "2034-01"
    assert not ra("02_base_proposal", {"housing_growth": 0.04})["fail"]
    assert not ra("02c_home_2034_360m", {"housing_growth": 0.04})["fail"]
    # 2032년 12개월 소득 공백: 1년 늦게 사는 B만 버팀
    gap = {"gap_start": "2032-01", "gap_months": 12}
    assert ra("02c_home_2034_360m", gap)["fail"] and not ra("02_base_proposal", gap)["fail"]
    # 실제 집값이 예산의 120%: A만 깨짐 (C는 예산 3.6억 × 1.2 = 4.32억)
    assert ra("02a_home_2034", {"home_price": 1.2})["fail"] and not ra("02c_home_2034_360m", {"home_price": 1.2})["fail"]


def test_runner_writes_files_and_refuses_overwrite(tmp_path):
    out = run_stress.run(n=4, runs_dir=tmp_path, stamp="20260101_000000")
    for name in ("cases.csv", "summary.json", "meta.json", "experiment.yaml", "stress_space.yaml"):
        assert (out / name).exists(), name
    with open(out / "cases.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 4 * 3
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert s["excluded_runs_with_checks"] == 0 and sum(p["n"] for p in s["plans"].values()) == 12
    for pair in s["pairs"].values():
        assert sum(pair.values()) == 4
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["engine_calls"] == 12 and len(meta["sha256"]["base.yaml"]) == 64
    with pytest.raises(FileExistsError):
        run_stress.run(n=4, runs_dir=tmp_path, stamp="20260101_000000")


def test_runner_reproducible(tmp_path):
    a = run_stress.run(n=3, runs_dir=tmp_path, stamp="20260101_000001")
    b = run_stress.run(n=3, runs_dir=tmp_path, stamp="20260101_000002")
    assert (a / "cases.csv").read_bytes() == (b / "cases.csv").read_bytes()


def test_inflation_moves_linked_rates_and_income_gap(space, cfg02):
    """D-029: 물가를 바꾸면 교육비 상승률·배우자 소득 증가율이 기본 간격을 유지하며 함께 움직이고,
    고객 소득 증가율 = 실질 소득 차이 + 물가."""
    x0 = base_point(space, cfg02)
    assert x0["real_income_gap"] == pytest.approx(0.0)
    c = apply(cfg02, space, {**x0, "inflation": 0.04, "real_income_gap": -0.01})
    eco = c["economy"]
    assert eco["inflation"] == 0.04 and eco["education_inflation"] == pytest.approx(0.04)
    assert eco["spouse_income_growth"] == pytest.approx(0.035)
    assert eco["client_income_growth"] == pytest.approx(0.03)
    assert eco["housing_growth"] == cfg02["economy"]["housing_growth"]       # 집값은 따로 흔듦


def test_same_real_income_holds_at_any_inflation(space, cfg02):
    """실질 소득 차이가 0이면 물가 수준이 바뀌어도 계획이 깨지지 않는다 (02, 나머지 기본값)."""
    x0 = base_point(space, cfg02)
    for inf in (0.01, 0.03, 0.04):
        assert not label(apply(cfg02, space, {**x0, "inflation": inf}), 0, "2027-01")["fail"]


def test_plus_must_name_another_variable(tmp_path):
    bad = tmp_path / "s.yaml"
    bad.write_text("variables:\n  x: {path: economy.inflation, kind: float, low: 0.0, high: 0.1, source: t, plus: y}\n",
                   encoding="utf-8")
    with pytest.raises(ConfigError, match="plus"):
        load_space(bad)
