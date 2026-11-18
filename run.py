"""시나리오 실행기.

사용법:
    python run.py --list
    python run.py 02_base_proposal

실행마다 runs/YYYYMMDD_HHMMSS_<시나리오>/[caseNN/] 에 (SPEC §8.3)
  - inputs.yaml       (병합된 실제 입력값 → 재현용)
  - loan_schedule.csv (엔진이 쓴 신용대출 일정, 엑셀식 원 단위)
  - monthly.csv / annual.csv / metrics.json (model/cashflow.py 결과)
상위 폴더에 meta.json(실행 시각, 시나리오, git 커밋, engine_version, git_dirty, 케이스별 불변식 위반 수),
그리드 실행이면 summary.csv(케이스 라벨 + 지표)를 남긴다. 과거 실행 폴더는 덮어쓰지 않는다.
"""
from __future__ import annotations

import argparse
import csv
import json
import subprocess
from datetime import datetime
from pathlib import Path

import yaml

from model.cashflow import ENGINE_VERSION, simulate
from model.config import ROOT, ConfigError, expand_grid, list_scenarios, load_scenario


def git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                       cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()
    except Exception:
        return None


def git_dirty() -> bool | None:
    """추적 중인 파일에 커밋 안 된 변경이 있으면 True (결과가 커밋과 다를 수 있음)."""
    try:
        out = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"],
                                      cwd=ROOT, text=True, stderr=subprocess.DEVNULL)
        return bool(out.strip())
    except Exception:
        return None


def flatten(d: dict, prefix: str = "") -> dict:
    """중첩 dict를 'A.min_cash_end' 같은 한 줄 키로 (summary.csv용). None은 빈 칸."""
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(flatten(v, key + "."))
        else:
            out[key] = v
    return out


def write_csv(path: Path, rows: list[dict]) -> None:
    fields = list(dict.fromkeys(k for r in rows for k in r))   # 케이스마다 키가 다를 수 있음 (스톡 세부 등)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, restval="")
        w.writeheader()
        w.writerows(rows)


def run(name: str, runs_dir: Path | None = None, stamp: str | None = None) -> Path:
    cfg, spec = load_scenario(name)
    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    out = (runs_dir or ROOT / "runs") / f"{stamp}_{name}"
    out.mkdir(parents=True)                       # 이미 있으면 오류 → 덮어쓰지 않음 (AGENTS.md 7장)

    cases, summary = [], []
    for i, (label, c) in enumerate(expand_grid(cfg, spec)):
        sub = out / f"case{i:02d}" if label else out
        sub.mkdir(exist_ok=True)
        with open(sub / "inputs.yaml", "w", encoding="utf-8") as f:
            yaml.safe_dump({"grid_label": label, **c}, f, allow_unicode=True, sort_keys=False)

        result = simulate(c)
        if result["loan_schedule"]:
            write_csv(sub / "loan_schedule.csv", result["loan_schedule"])
        write_csv(sub / "monthly.csv", result["monthly"])
        write_csv(sub / "annual.csv", result["annual"])
        metrics = {"metrics": result["metrics"], "checks": result["checks"],
                   "stock": result["stock"], "assumptions_used": result["assumptions_used"]}
        (sub / "metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")

        cases.append({"case": sub.name if label else None, "grid_label": label, "checks": len(result["checks"])})
        summary.append({"case": sub.name if label else name, "grid_label": label or "",
                        **flatten(result["metrics"])})
        if result["checks"]:
            print(f"[경고] {label or name}: 불변식 위반 {len(result['checks'])}건 → {sub / 'metrics.json'} (SPEC §10 C9)")

    if any(c["grid_label"] for c in cases):
        write_csv(out / "summary.csv", summary)

    meta = {"scenario": name, "title": spec.get("name"), "run_at": stamp,
            "git_commit": git_commit(), "git_dirty": git_dirty(), "engine_version": ENGINE_VERSION,
            "assumptions_version": cfg["meta"]["version"], "cases": cases,
            "note": "결과는 시험 입력 기반 모의 결과이며 예측이 아니다. 공적연금은 미확인 추정치"}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[{spec.get('name')}] 결과 저장: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario", nargs="?")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    if a.list or not a.scenario:
        print("\n".join(list_scenarios()))
    else:
        try:
            run(a.scenario)
        except ConfigError as e:
            raise SystemExit(f"입력 오류: {e}")
