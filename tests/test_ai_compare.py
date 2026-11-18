"""계획 붕괴 지도 4단계 (DECISIONS D-032): LHS 표본 성질, 한 변수씩 판정 지표, 같은 예산 비교 실행."""
import json
from collections import Counter

import numpy as np
import pytest

from ai import run_compare
from ai.sampling import lhs_sample
from ai.space import load_space, random_sample
from model.cashflow import ym


@pytest.fixture(scope="module")
def space():
    return load_space()


def test_lhs_float_one_point_per_stratum(space):
    n = 97
    xs = lhs_sample(space, n, 7)
    for name, v in space.items():
        if v["kind"] != "float":
            continue
        cells = sorted(int((x[name] - v["low"]) / (v["high"] - v["low"]) * n) for x in xs)
        assert cells == list(range(n)), name


def test_lhs_integer_cells_nearly_even(space):
    n = 200
    xs = lhs_sample(space, n, 8)
    for name, v in space.items():
        if v["kind"] == "float":
            continue
        lo, hi = (ym(v["low"]), ym(v["high"])) if v["kind"] == "month" else (int(v["low"]), int(v["high"]))
        k = hi - lo + 1
        cnt = Counter(ym(x[name]) if v["kind"] == "month" else x[name] for x in xs)
        if n >= k:
            assert set(cnt) == set(range(lo, hi + 1)), name           # 값마다 적어도 하나
        assert all(abs(cnt.get(i, 0) - n / k) <= 2 for i in range(lo, hi + 1)), name


def test_lhs_in_range_and_same_types_as_random(space):
    xs, rs = lhs_sample(space, 50, 9), random_sample(space, 5, 9)
    for x in xs:
        assert set(x) == set(space)
        for name, v in space.items():
            assert type(x[name]) is type(rs[0][name]), name
            if v["kind"] == "month":
                assert len(x[name]) == 7 and ym(v["low"]) <= ym(x[name]) <= ym(v["high"])
            else:
                assert v["low"] <= x[name] <= v["high"], name


def test_lhs_same_seed_same_sample(space):
    assert lhs_sample(space, 30, 11) == lhs_sample(space, 30, 11)
    assert lhs_sample(space, 30, 11) != lhs_sample(space, 30, 12)


def test_classify_metrics():
    y = np.array([-5e6, -2e6, 3e6, 4e7])
    m = run_compare.classify([True, False, False, True], y, 0, 1e7)
    assert m["accuracy"] == 0.5 and m["missed_fail_rate"] == 0.5 and m["false_alarm_rate"] == 0.5
    assert m["near_n"] == 3 and m["near_accuracy"] == pytest.approx(2 / 3) and m["mae_won"] is None


def test_quick_run_writes_files(tmp_path):
    out = run_compare.run(quick=True, runs_dir=tmp_path, stamp="20260101_000000")
    for name in ("curve.csv", "summary.json", "report.md", "meta.json", "experiment.yaml", "stress_space.yaml",
                 "figures/compare_curve.png"):
        assert (out / name).exists(), name
    s = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    q, qa = run_compare.QUICK, run_compare.QUICK_ACTIVE
    assert set(s["by_method"]) == {"random", "lhs", "active"}
    assert all(s["by_method"][m][str(n)]["accuracy"]["n"] == q["repeats"] for m in s["by_method"] for n in q["budgets"])
    c = s["engine_calls"]
    assert c["test"] == qa["test_n"]
    assert c["random"] == c["active"] == q["repeats"] * max(q["budgets"])      # 누적 예산
    assert c["lhs"] == q["repeats"] * sum(q["budgets"])                         # 예산마다 따로
    assert s["oat"]["engine_calls"] == c["oat"] > 0 and s["oat"]["mae_won"] is None
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    assert meta["engine_calls"] == sum(c.values())
    assert "AI 능동 탐색" in (out / "report.md").read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        run_compare.run(quick=True, runs_dir=tmp_path, stamp="20260101_000000")
