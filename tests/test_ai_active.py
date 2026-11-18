"""계획 붕괴 지도 2단계 (DECISIONS D-025·D-026): margin 라벨, 대리모형 위원회, 능동 탐색 예산, 실행 기록."""
import json

import numpy as np
import pytest

from ai import run_active
from ai.labels import label
from ai.space import apply, axis_values, base_point, load_space, random_sample
from ai.surrogate import Committee, active_search, evaluate, random_search, straddle
from model.config import ConfigError, load_scenario


@pytest.fixture(scope="module")
def space():
    return load_space()


@pytest.fixture(scope="module")
def cfg02():
    return load_scenario("02_base_proposal")[0]


def test_margin_skips_2026_and_agrees_with_fail(space, cfg02):
    plain = label(cfg02, 0, "2027-01")
    assert plain["min_cash_month"] < "2027-01" and plain["margin_month"] >= "2027-01"
    assert plain["margin"] > plain["min_cash"] > 0          # 2026 최저 630만보다 2027 이후 최저가 큼
    for x in random_sample(space, 40, 3):
        r = label(apply(cfg02, space, x), 0, "2027-01")
        assert r["fail"] == (r["margin"] < 0)


def test_base_point_and_axis_values(space, cfg02):
    x0 = base_point(space, cfg02)
    assert x0["gap_months"] == 0 and x0["gap_start"] == "2027-01"
    assert axis_values(space["gap_months"], 30) == list(range(13))
    months = axis_values(space["gap_start"], 5)
    assert months[0] == "2027-01" and months[-1] == "2035-01" and len(months) == 5   # 끝 = 권고 매입월 (D-041)


def test_straddle_prefers_boundary_and_disagreement():
    s = straddle(np.array([0.0, 5e7, 5e7]), np.array([1e6, 1e6, 6e7]), 0, 1.96)
    assert s[0] > s[1] and s[2] > s[1]


def test_committee_learns_simple_boundary():
    rng = np.random.default_rng(0)
    X = rng.uniform(-1, 1, (300, 2))
    y = (X[:, 0] + 0.5 * X[:, 1]) * 1e7
    model = Committee(0, n_trees=50).fit(X, y)
    Xt = rng.uniform(-1, 1, (300, 2))
    assert evaluate(model, Xt, (Xt[:, 0] + 0.5 * Xt[:, 1]) * 1e7, 0, 2e6)["accuracy"] > 0.9


def test_active_and_random_use_same_budget():
    rng = np.random.default_rng(1)
    pool = rng.uniform(-1, 1, (200, 2))
    calls = {"a": 0, "r": 0}

    def f(key):
        def g(i):
            calls[key] += 1
            return float(pool[i, 0]) * 1e7
        return g
    a = active_search(f("a"), pool, 60, 20, 10, 0, 1.96, 5, [40, 60])
    r = random_search(f("r"), pool, 5, [40, 60])
    assert calls == {"a": 60, "r": 60} and len(set(a["chosen"])) == 60
    assert a["chosen"][:20] == r["chosen"][:20]              # 처음 무작위 표본은 같다 (공정 비교)
    assert set(a["models"]) == set(r["models"]) == {40, 60}
    assert all(row["engine"] == pool[row["candidate"], 0] * 1e7 for row in a["log"])


def test_bad_checkpoints_rejected():
    with pytest.raises(ConfigError):
        run_active.check_settings({"checkpoints": [55], "n_init": 50, "batch": 25, "pool_n": 100})


def test_quick_run_writes_files(tmp_path):
    out = run_active.run(quick=True, runs_dir=tmp_path, stamp="20260101_000000")
    for name in ("test_set.csv", "learning_curve.csv", "active_log.csv", "slices.csv", "summary.json", "meta.json",
                 "figures/learning_curve.png", "figures/importance.png"):
        assert (out / name).exists(), name
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert set(s["curve_mean"]) == {"active", "random"} and len(s["permutation_importance_active_final"]) == 8
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    q = run_active.QUICK
    assert meta["engine_calls"] == q["test_n"] + 2 * max(q["checkpoints"]) + 25   # 평가 + 두 방법 + 격자 5×5
    with pytest.raises(FileExistsError):
        run_active.run(quick=True, runs_dir=tmp_path, stamp="20260101_000000")


def test_signed_log_round_trip_keeps_sign():
    from ai.surrogate import from_t, to_t
    v = np.array([-9e8, -1e6, -1.0, 0.0, 1.0, 6.3e6, 1.5e7])
    assert np.allclose(from_t(to_t(v)), v) and (np.sign(to_t(v)) == np.sign(v)).all()
    assert to_t(0) == 0
