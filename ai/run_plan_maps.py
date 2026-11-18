"""세 안 각각의 붕괴 지도 격자 (DECISIONS D-059).

ai.run_active의 붕괴 지도는 active.plan(권고안 B) 하나로만 계산한다. 이 스크립트는 같은 축·같은 칸으로
plans에 있는 세 안을 모두 계산해, 웹에서 고른 안의 지도를 바로 보여 줄 수 있게 한다.
권고안 B는 기존 지도(--check-against의 slices.csv)와 칸마다 같아야 한다(같은 계산 방식인지 검증).

사용법:
    python -m ai.run_plan_maps --check-against runs/20261108_165138_ai_active
    python -m ai.run_plan_maps --quick      # 칸 5개로 동작만 확인

runs/YYYYMMDD_HHMMSS_ai_plan_maps/ 에
  - slices.csv     안 × 지도 × 칸별 엔진 값 (margin = margin_from 이후 은퇴 전 최저 현금, fail = 은퇴 전 cash_floor 미만)
  - summary.json   안·지도별 칸 수와 바닥난 칸 수, 기존 B 지도와의 대조 결과
  - meta.json
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import time
from datetime import datetime
from pathlib import Path

from ai.labels import label
from ai.run_stress import EXPERIMENT, sha256
from ai.space import SPACE, apply, axis_values, base_point, check_paths, load_space
from model.cashflow import ENGINE_VERSION
from model.config import ASSUMPTIONS, ConfigError, ROOT, load_scenario, load_yaml
from run import git_commit, git_dirty, write_csv


def plan_slices(plan: str, space: dict, floor: float, margin_from: str, pairs: list, grid: int) -> list[dict]:
    """나머지 변수는 그 안의 기본값, 두 변수만 격자로 바꾼 엔진 결과 (run_active.slice_maps와 같은 점)."""
    cfg = load_scenario(plan)[0]
    check_paths(space, cfg)
    x0 = base_point(space, cfg)
    rows = []
    for p, q in pairs:
        for u in axis_values(space[p], grid):
            for v in axis_values(space[q], grid):
                x = {**x0, p: u, q: v}
                r = label(apply(cfg, space, x), floor, margin_from)
                rows.append({"plan": plan, "pair": f"{p}×{q}", "x_name": p, "x": x[p], "y_name": q, "y": x[q],
                             "engine_margin": r["margin"], "engine_fail": r["fail"], "fail_type": r["fail_type"],
                             "early_fail": r["fail"] != (r["margin"] < floor)})
    return rows


def compare_with(rows: list[dict], plan: str, ref_dir: Path) -> dict:
    """기존 run_active 지도(같은 안)와 칸마다 margin·fail이 같은지."""
    def key(pair, x, y):          # 월 축은 글자 그대로, 숫자 축은 반올림해 비교 (CSV 글자 표기 차이 무시)
        def k(v):
            try:
                return round(float(v), 9)
            except ValueError:
                return str(v)
        return pair, k(x), k(y)
    with open(ref_dir / "slices.csv", encoding="utf-8-sig") as f:
        ref = {key(r["pair"], r["x"], r["y"]): r for r in csv.DictReader(f)}
    mine = [r for r in rows if r["plan"] == plan]
    diff = []
    for r in mine:
        k = key(r["pair"], r["x"], r["y"])
        o = ref.get(k)
        if o is None or abs(float(o["engine_margin"]) - r["engine_margin"]) > 0.5 \
                or (o["engine_fail"] == "True") != r["engine_fail"]:
            diff.append({"cell": list(k), "ref": None if o is None else [o["engine_margin"], o["engine_fail"]],
                         "new": [r["engine_margin"], r["engine_fail"]]})
    return {"plan": plan, "reference": str(ref_dir.relative_to(ROOT) if ref_dir.is_relative_to(ROOT) else ref_dir),
            "cells": len(mine), "reference_cells": len(ref), "different": len(diff), "examples": diff[:5]}


def run(quick: bool = False, check_against: Path | None = None, runs_dir: Path | None = None,
        experiment: Path = EXPERIMENT, space_path: Path = SPACE) -> Path:
    t0 = time.time()
    exp = load_yaml(experiment)
    a = exp["active"]
    grid = 5 if quick else a["slices"]["grid"]
    pairs = a["slices"]["pairs"]
    space = load_space(space_path)
    floor = exp["failure"]["cash_floor"]

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = (runs_dir or ROOT / "runs") / f"{stamp}_ai_plan_maps"
    out.mkdir(parents=True)                       # 이미 있으면 오류 → 덮어쓰지 않음 (AGENTS.md 7장)

    rows = []
    for plan in exp["plans"]:
        t = time.time()
        rows += plan_slices(plan, space, floor, a["margin_from"], pairs, grid)
        print(f"  {plan}: {sum(r['plan'] == plan for r in rows)}칸, {time.time() - t:.0f}초")
    write_csv(out / "slices.csv", rows)

    per = {plan: {f"{p}×{q}": {"cells": sum(1 for r in rows if r["plan"] == plan and r["pair"] == f"{p}×{q}"),
                               "fail": sum(1 for r in rows if r["plan"] == plan and r["pair"] == f"{p}×{q}" and r["engine_fail"]),
                               "early_fail": sum(1 for r in rows if r["plan"] == plan and r["pair"] == f"{p}×{q}" and r["early_fail"])}
                  for p, q in pairs} for plan in exp["plans"]}
    summary = {"plans": exp["plans"], "grid": grid, "pairs": [f"{p}×{q}" for p, q in pairs],
               "margin_from": a["margin_from"], "cash_floor": floor, "per_plan": per,
               "note": "나머지 변수는 각 안의 기본값. 색 = margin_from 이후 은퇴 전 최저 현금. "
                       "early_fail = margin_from 이전에 이미 바닥나 margin만으로는 판정이 안 되는 칸 수"}
    if check_against and not quick:
        summary["check"] = compare_with(rows, a["plan"], check_against)
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.copy(experiment, out / "experiment.yaml")
    shutil.copy(space_path, out / "stress_space.yaml")
    meta = {"run_at": stamp, "quick": quick, "grid": grid, "engine_calls": len(rows),
            "seconds": round(time.time() - t0, 1), "git_commit": git_commit(), "git_dirty": git_dirty(),
            "engine_version": ENGINE_VERSION,
            "sha256": {"base.yaml": sha256(ASSUMPTIONS), "experiment.yaml": sha256(experiment),
                       "stress_space.yaml": sha256(space_path)},
            "note": "시험 입력 기반 모의 결과이며 예측이 아니다. 범위는 미확인 임시값(D-025)"}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[세 안 지도] 엔진 {len(rows)}회, {meta['seconds']}초 → "
          f"{out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    if "check" in summary:
        c = summary["check"]
        print(f"  기존 {c['plan']} 지도 대조: {c['cells']}칸 중 다른 칸 {c['different']}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--check-against", type=Path, help="기존 run_active 결과 폴더 (권고안 B 지도 대조)")
    args = ap.parse_args()
    run(args.quick, args.check_against)
