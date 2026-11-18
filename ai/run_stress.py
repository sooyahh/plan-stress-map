"""계획 붕괴 지도 1단계: 무작위 기준선 실행 (DECISIONS D-025).

사용법:
    python -m ai.run_stress            # experiment.yaml의 n
    python -m ai.run_stress --n 200

모든 안(plans)에 같은 표본을 넣어 runs/YYYYMMDD_HHMMSS_ai_stress_map/ 에
  - cases.csv     (표본 번호·안·변수 값·라벨, 표본 × 안 한 줄씩)
  - summary.json  (안별 실패 비율·유형, 안끼리 짝 비교)
  - meta.json     (시각, git, 엔진 버전, base.yaml·설정 파일 sha256, seed)
  - experiment.yaml / stress_space.yaml (실행에 쓴 설정 사본)
를 남긴다. 엔진 불변식 위반(checks)이 있는 실행은 비율 계산에서 뺀다. 과거 폴더는 덮어쓰지 않는다.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import itertools
import json
import shutil
from datetime import datetime
from pathlib import Path

from ai.labels import label
from ai.space import SPACE, apply, check_paths, load_space, random_sample
from model.cashflow import ENGINE_VERSION
from model.config import ASSUMPTIONS, ROOT, load_scenario, load_yaml
from run import git_commit, git_dirty, write_csv

EXPERIMENT = Path(__file__).resolve().parent / "experiment.yaml"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(rows: list[dict], plans: list[str]) -> dict:
    valid = [r for r in rows if r["checks"] == 0]
    by_plan = {}
    for p in plans:
        rs = [r for r in valid if r["plan"] == p]
        fails = [r for r in rs if r["fail"]]
        by_plan[p] = {"n": len(rs), "fail": len(fails), "fail_share": len(fails) / len(rs) if rs else None,
                      "by_type": {t: sum(r["fail_type"] == t for r in fails) for t in ("jeonse", "home", "other")},
                      "by_cause": dict(collections.Counter(r["fail_cause"] for r in fails).most_common())}
    fail = {(r["sample"], r["plan"]): r["fail"] for r in valid}
    samples = sorted({r["sample"] for r in valid})
    pairs = {}
    for a, b in itertools.combinations(plans, 2):
        both = [s for s in samples if (s, a) in fail and (s, b) in fail]
        pairs[f"{a} vs {b}"] = {
            "only_first_fails": sum(fail[s, a] and not fail[s, b] for s in both),
            "only_second_fails": sum(fail[s, b] and not fail[s, a] for s in both),
            "both_fail": sum(fail[s, a] and fail[s, b] for s in both),
            "both_hold": sum(not fail[s, a] and not fail[s, b] for s in both)}
    return {"excluded_runs_with_checks": len(rows) - len(valid), "plans": by_plan, "pairs": pairs,
            "note": "실패 비율은 stress_space.yaml 범위(사람이 정한 시험 범위) 안의 비율이며 확률이 아니다"}


def run(n: int | None = None, runs_dir: Path | None = None, stamp: str | None = None,
        experiment: Path = EXPERIMENT, space_path: Path = SPACE) -> Path:
    exp = load_yaml(experiment)
    space = load_space(space_path)
    n = n or exp["baseline_random"]["n"]
    cfgs = {p: load_scenario(p)[0] for p in exp["plans"]}
    for c in cfgs.values():
        check_paths(space, c)

    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    out = (runs_dir or ROOT / "runs") / f"{stamp}_ai_stress_map"
    out.mkdir(parents=True)                       # 이미 있으면 오류 → 덮어쓰지 않음 (AGENTS.md 7장)

    xs = random_sample(space, n, exp["seed"])
    floor = exp["failure"]["cash_floor"]
    rows = []
    for i, x in enumerate(xs):
        for p, cfg in cfgs.items():
            rows.append({"sample": i, "plan": p, **x, **label(apply(cfg, space, x), floor)})

    write_csv(out / "cases.csv", rows)
    summary = summarize(rows, exp["plans"])
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.copy(experiment, out / "experiment.yaml")
    shutil.copy(space_path, out / "stress_space.yaml")
    meta = {"run_at": stamp, "method": "random", "n_samples": n, "seed": exp["seed"], "plans": exp["plans"],
            "engine_calls": len(rows), "git_commit": git_commit(), "git_dirty": git_dirty(),
            "engine_version": ENGINE_VERSION,
            "sha256": {"base.yaml": sha256(ASSUMPTIONS), "experiment.yaml": sha256(experiment),
                       "stress_space.yaml": sha256(space_path)},
            "note": "시험 입력 기반 모의 결과이며 예측이 아니다. 범위는 미확인 임시값(D-025)"}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[계획 붕괴 지도] 엔진 {len(rows)}회 → {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int)
    run(ap.parse_args().n)
