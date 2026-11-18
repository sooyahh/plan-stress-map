"""계획 붕괴 지도 2단계: 능동 탐색 vs 무작위 (같은 엔진 호출 예산) + 붕괴 지도 (DECISIONS D-025).

사용법:
    python -m ai.run_active
    python -m ai.run_active --quick     # 작은 설정으로 동작만 확인

runs/YYYYMMDD_HHMMSS_ai_active/ 에
  - test_set.csv         평가 표본(학습에 안 씀)과 엔진 최저 현금
  - learning_curve.csv   방법 × 반복 × 예산별 평가 지표
  - active_log.csv       반복 0의 능동 선택 기록 (왜 골랐나: 예측 평균·표준편차·점수, 엔진 참값, 예측이 맞았나)
  - slices.csv           붕괴 지도 격자의 엔진 값과 대리모형 예측
  - summary.json / meta.json / figures/*.png
대리모형 예측은 탐색 순서와 비교용이다. 붕괴 지도 색은 엔진 값, 선은 대리모형이 본 경계다.
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from ai import figures
from ai.labels import label
from ai.run_stress import EXPERIMENT, sha256
from ai.space import SPACE, apply, axis_values, base_point, check_paths, features, load_space, random_sample
from ai.surrogate import active_search, evaluate, from_t, random_search, to_t
from model.cashflow import ENGINE_VERSION
from model.config import ASSUMPTIONS, ConfigError, ROOT, load_scenario, load_yaml
from run import git_commit, git_dirty, write_csv

QUICK = {"pool_n": 300, "test_n": 200, "n_init": 20, "batch": 10, "checkpoints": [40, 60], "repeats": 1,
         "slices": {"grid": 5, "pairs": [["real_income_gap", "housing_growth"]]}}


class Engine:
    """표본 → 엔진 라벨. 호출 수를 세어 방법별 예산이 같은지 확인한다."""

    def __init__(self, cfg: dict, space: dict, floor: float, margin_from: str):
        self.cfg, self.space, self.floor, self.margin_from, self.calls = cfg, space, floor, margin_from, 0

    def __call__(self, x: dict) -> dict:
        self.calls += 1
        r = label(apply(self.cfg, self.space, x), self.floor, self.margin_from)
        if r["fail"] != (r["margin"] < self.floor):
            raise ConfigError(f"margin_from({self.margin_from}) 이전에 실패가 있어 margin으로 실패를 판정할 수 없음: {x}")
        return r


def check_settings(a: dict) -> None:
    for c in a["checkpoints"]:
        if c < a["n_init"] or (c - a["n_init"]) % a["batch"]:
            raise ConfigError(f"active.checkpoints {c}: n_init({a['n_init']}) 이상이고 (값 − n_init)이 batch({a['batch']})의 배수여야 함")
    if max(a["checkpoints"]) > a["pool_n"]:
        raise ConfigError("active.checkpoints 최댓값이 pool_n보다 큼")


def importance(model, X: np.ndarray, y: np.ndarray, floor: float, names: list[str], seed: int) -> dict:
    """변수 하나씩 섞었을 때 실패 판별 정확도가 얼마나 떨어지나 (순열 중요도, 대리모형 기준)."""
    rng = np.random.default_rng(seed)
    base = evaluate(model, X, y, floor, 0)["accuracy"]
    out = {}
    for j, n in enumerate(names):
        Xp = X.copy()
        Xp[:, j] = rng.permutation(Xp[:, j])
        out[n] = base - evaluate(model, Xp, y, floor, 0)["accuracy"]
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def slice_maps(engine: Engine, space: dict, model, a: dict) -> tuple[list[dict], dict]:
    """나머지 변수는 기본값, 두 변수만 격자로 바꾼 엔진 결과와 대리모형 예측."""
    x0 = base_point(space, engine.cfg)
    rows, agree = [], {}
    for p, q in a["slices"]["pairs"]:
        pts = [{**x0, p: u, q: v} for u in axis_values(space[p], a["slices"]["grid"])
               for v in axis_values(space[q], a["slices"]["grid"])]
        X = np.array([features(space, x) for x in pts])
        mean, std = model.predict(X)
        same = 0
        for x, m, s in zip(pts, mean, std):
            r = engine(x)
            same += r["fail"] == (m < to_t(engine.floor))
            rows.append({"pair": f"{p}×{q}", "x_name": p, "x": x[p], "y_name": q, "y": x[q],
                         "engine_margin": r["margin"], "engine_fail": r["fail"], "fail_type": r["fail_type"],
                         "pred_won": float(from_t(m)), "pred_mean_t": float(m), "pred_std_t": float(s)})
        agree[f"{p}×{q}"] = same / len(pts)
    return rows, agree


def run(quick: bool = False, runs_dir: Path | None = None, stamp: str | None = None,
        experiment: Path = EXPERIMENT, space_path: Path = SPACE) -> Path:
    t0 = time.time()
    exp = load_yaml(experiment)
    a = {**exp["active"], **(QUICK if quick else {})}
    check_settings(a)
    space = load_space(space_path)
    cfg = load_scenario(a["plan"])[0]
    check_paths(space, cfg)
    floor, seed, names = exp["failure"]["cash_floor"], exp["seed"], list(space)

    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    out = (runs_dir or ROOT / "runs") / f"{stamp}_ai_active"
    out.mkdir(parents=True)                       # 이미 있으면 오류 → 덮어쓰지 않음 (AGENTS.md 7장)
    (out / "figures").mkdir()

    engine = Engine(cfg, space, floor, a["margin_from"])
    pool_x = random_sample(space, a["pool_n"], seed + 1)
    pool = np.array([features(space, x) for x in pool_x])
    test_x = random_sample(space, a["test_n"], seed + 2)
    test_r = [engine(x) for x in test_x]
    X_test = np.array([features(space, x) for x in test_x])
    y_test = np.array([r["margin"] for r in test_r])
    write_csv(out / "test_set.csv", [{"i": i, **x, **r} for i, (x, r) in enumerate(zip(test_x, test_r))])

    curve, final = [], {}
    for rep in range(a["repeats"]):
        rseed = seed + 100 + rep
        for method in ("active", "random"):
            calls0 = engine.calls
            label_fn = lambda i: engine(pool_x[i])["margin"]
            if method == "active":
                res = active_search(label_fn, pool, max(a["checkpoints"]), a["n_init"], a["batch"], floor,
                                    a["straddle_k"], rseed, a["checkpoints"])
                if rep == 0:
                    write_csv(out / "active_log.csv", res["log"])
            else:
                res = random_search(label_fn, pool, rseed, a["checkpoints"])
            assert engine.calls - calls0 == max(a["checkpoints"])       # 같은 예산
            for n, model in res["models"].items():
                curve.append({"method": method, "repeat": rep, "budget": n,
                              "fail_found": int(sum(v < floor for v in res["y"][:n])),
                              **evaluate(model, X_test, y_test, floor, a["near_won"])})
            if rep == 0:
                final[method] = res["models"][max(a["checkpoints"])]
    write_csv(out / "learning_curve.csv", curve)

    imp = importance(final["active"], X_test, y_test, floor, names, seed)
    slice_rows, agree = slice_maps(engine, space, final["active"], a)
    write_csv(out / "slices.csv", slice_rows)

    def mean_of(method, n, key):
        vals = [r[key] for r in curve if r["method"] == method and r["budget"] == n and r[key] is not None]
        return float(np.mean(vals)) if vals else None
    keys = ("accuracy", "near_accuracy", "missed_fail_rate", "false_alarm_rate", "mae_won", "fail_found")
    summary = {
        "plan": a["plan"], "test_fail_share": float((y_test < floor).mean()),
        "test_near_n": int((np.abs(y_test - floor) < a["near_won"]).sum()),
        "curve_mean": {m: {n: {k: mean_of(m, n, k) for k in keys} for n in a["checkpoints"]}
                       for m in ("active", "random")},
        "permutation_importance_active_final": imp,
        "slice_agreement_engine_vs_surrogate": agree,
        "note": "평가 표본은 학습에 쓰지 않은 엔진 결과. 실패 비율은 stress_space.yaml 범위 안의 비율이며 확률이 아니다",
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    figures.learning_curves(curve, out / "figures" / "learning_curve.png")
    figures.importance_bar(imp, out / "figures" / "importance.png")
    for pair in agree:
        figures.slice_map([r for r in slice_rows if r["pair"] == pair], floor, out / "figures" / f"map_{pair}.png")

    shutil.copy(experiment, out / "experiment.yaml")
    shutil.copy(space_path, out / "stress_space.yaml")
    meta = {"run_at": stamp, "quick": quick, "settings": a, "seed": seed, "engine_calls": engine.calls,
            "seconds": round(time.time() - t0, 1), "git_commit": git_commit(), "git_dirty": git_dirty(),
            "engine_version": ENGINE_VERSION,
            "sha256": {"base.yaml": sha256(ASSUMPTIONS), "experiment.yaml": sha256(experiment),
                       "stress_space.yaml": sha256(space_path)},
            "note": "시험 입력 기반 모의 결과이며 예측이 아니다. 범위는 미확인 임시값(D-025)"}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[능동 탐색] 엔진 {engine.calls}회, {meta['seconds']}초 → "
          f"{out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    run(ap.parse_args().quick)
