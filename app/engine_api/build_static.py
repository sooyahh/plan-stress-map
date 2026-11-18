"""결과 웹 데이터 생성: app/manifest.yaml의 실행 폴더 → app/static-data/results.json + figures/ (DECISIONS D-034).

    python -m app.engine_api.build_static            # app/static-data/ 를 다시 만든다
    python -m app.engine_api.build_static --out DIR  # 다른 폴더에 (테스트용)

숫자는 모두 실행 폴더의 원본 파일(또는 세 안의 기본 가정 엔진 계산)에서 읽고, 묶음마다 `source`에 출처 경로를 남긴다.
실행 폴더의 base.yaml·stress_space.yaml 해시가 지금 파일과 다르면 멈춘다(오래된 결과가 섞이지 않게).
율은 소수(0.02 = 2%), 금액은 원 단위 반올림 정수. 실패 비율은 시험 범위 안의 비율이지 확률이 아니다.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path

from ai.describe import CAUSES, FAIL_TYPES, NAMES, SHORT
from app.engine_api.service import (CONTRACT_VERSION, KST, NOTICE, SCENARIO_TEXT, SPACE_VERSION, _defaults, _won,
                                    handle)
from ai.space import load_space
from model.cashflow import ENGINE_VERSION
from model.config import ROOT, ConfigError, load_scenario, load_yaml
from run import git_commit, git_dirty

RESULTS_VERSION = "1.0"
MANIFEST = ROOT / "app" / "manifest.yaml"
OUT = ROOT / "app" / "static-data"
CHECKED = {"base.yaml": ROOT / "assumptions" / "base.yaml", "stress_space.yaml": ROOT / "ai" / "stress_space.yaml"}
PAIR_FIGURES = {"real_income_gap×housing_growth": "map_real_income_housing.png",
                "gap_start×gap_months": "map_gap.png", "home_price×inflation": "map_home_inflation.png"}
NOTES = {   # 화면에 그대로 나가는 안내문. 실행 폴더의 기술 메모(파일 이름·결정 번호)는 쓰지 않는다
    "stress_map": "같은 2,000가지 미래를 세 안에 똑같이 넣어 계산기로 계산한 결과입니다. "
                  "미래는 팀이 정한 범위 안에서 고르게 만든 것이라, 깨진 비율은 확률이 아닙니다.",
    "maps": "다른 가정은 기본값에 두고 두 가지만 바꿔 가며 계산기로 계산한 격자입니다. "
            "일치율은 AI 예측 모델이 그은 경계가 계산기 결과와 같은 칸의 비율입니다.",
    "thresholds": "모든 조건과 숫자는 계산기로 다시 계산해 확인한 값입니다. 범위는 아직 근거를 확인하지 않은 임시값입니다.",
    "compare": "시험에는 어느 방법도 학습에 쓰지 않은 미래 3,000가지의 계산기 결과를 썼습니다. "
               "범위는 임시값이고, 비율은 확률이 아닙니다.",
}
METHODS = [("active", "AI 능동 탐색"), ("random", "무작위"), ("lhs", "LHS(라틴 하이퍼큐브)")]
METRICS = [   # (키, 표시명, 좋은 방향, 단위)
    ("accuracy", "정확도", "high", "ratio"), ("near_accuracy", "경계 근처 정확도", "high", "ratio"),
    ("missed_fail_rate", "놓친 실패 비율", "low", "ratio"), ("false_alarm_rate", "헛경보 비율", "low", "ratio"),
    ("mae_won", "최저 현금 예측 오차(평균)", "low", "won"), ("fail_found", "찾은 실패 수", "high", "count"),
]


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def _csv(p: Path) -> list[dict]:
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def _num(v: str):
    return None if v in ("", None) else float(v)


def _bool(v: str) -> bool:
    return v == "True"


def load_manifest(path: Path = MANIFEST) -> dict[str, Path]:
    """{역할: 실행 폴더}. 폴더·meta.json이 없거나 입력 해시가 지금 파일과 다르면 ConfigError."""
    m = load_yaml(path)
    roles = {"stress_map", "active", "rules", "compare", "plan_maps"}
    if set(m.get("runs", {})) != roles:
        raise ConfigError(f"manifest runs 키는 {sorted(roles)} 이어야 함 (입력={sorted(m.get('runs', {}))})")
    current = {n: _sha(p) for n, p in CHECKED.items()}
    runs = {}
    for role, rel in m["runs"].items():
        d = ROOT / rel
        if not (d / "meta.json").exists():
            raise ConfigError(f"{role}: 실행 폴더 또는 meta.json 없음 ({rel})")
        sha = _json(d / "meta.json").get("sha256", {})
        for name, h in current.items():
            if sha.get(name) != h:
                raise ConfigError(f"{role}: {rel}의 {name} 해시가 지금 파일과 다름 — 다시 실행하거나 manifest를 고칠 것")
        runs[role] = d
    return runs


def _source_meta(runs: dict[str, Path]) -> dict:
    out = {}
    for role, d in runs.items():
        meta = _json(d / "meta.json")
        out[role] = {"path": _rel(d), "run_at": meta.get("run_at"), "git_commit": meta.get("git_commit"),
                     "git_dirty": meta.get("git_dirty"), "engine_version": meta.get("engine_version"),
                     "engine_calls": meta.get("engine_calls"), "sha256": meta.get("sha256", {})}
    return out


def plans_section(plan_codes: list[str]) -> list[dict]:
    """세 안의 기본 가정(충격 없음) 결과. 조건 시험 계산 함수와 같은 경로로 엔진을 돌린다."""
    space = load_space()
    out = []
    for code in plan_codes:
        cfg, spec = load_scenario(code)
        status, body = handle({"contract_version": CONTRACT_VERSION, "scenario": code, "inputs": _defaults(space, cfg)})
        if status != 200 or body["engine_checks"]:
            raise ConfigError(f"{code}: 기본 가정 계산 실패 또는 엔진 불변식 위반")
        v, r = body["verdict"], body["retirement"]
        out.append({"code": code, "name": spec["name"], "description": SCENARIO_TEXT[code](cfg),
                    "base": {"failed": v["failed"], "min_cash": v["min_cash"], "min_cash_month": v["min_cash_month"],
                             "margin": v["margin"], "margin_month": v["margin_month"],
                             "emergency_after_move": body["emergency_after_move"],
                             "pension_depleted_age": r["pension_depleted_age"], "final_net_worth": r["final_net_worth"]},
                    "source": "엔진 직접 계산(조건 시험 계산 함수, 시나리오 기본값)"})
    return out


def stress_section(d: Path) -> dict:
    s = _json(d / "summary.json")
    plans = []
    for code, p in s["plans"].items():
        plans.append({"code": code, "n": p["n"], "fail": p["fail"], "fail_share": p["fail_share"],
                      "by_cause": [{"cause": c, "label": CAUSES[c], "count": n}
                                   for c, n in sorted(p["by_cause"].items(), key=lambda t: -t[1])],
                      "by_type": [{"type": t, "label": FAIL_TYPES[t], "count": n} for t, n in p["by_type"].items()]})
    pairs = []
    for key, p in s["pairs"].items():
        a, b = key.split(" vs ")
        pairs.append({"a": a, "b": b, "only_a_fails": p["only_first_fails"], "only_b_fails": p["only_second_fails"],
                      "both_fail": p["both_fail"], "both_hold": p["both_hold"]})
    return {"plans": plans, "pairs": pairs, "note": NOTES["stress_map"], "source": _rel(d / "summary.json")}


def _grid(rows: list[dict], pair: str, source: Path) -> dict:
    """slices.csv의 한 지도 → {pair, x, y, margin[y][x], fail[y][x], source}."""
    rs = [r for r in rows if r["pair"] == pair]
    if not rs:
        raise ConfigError(f"{_rel(source)}에 {pair} 없음")
    xn, yn = rs[0]["x_name"], rs[0]["y_name"]
    conv = (lambda v: v) if xn == "gap_start" else float
    convy = (lambda v: v) if yn == "gap_start" else float
    xs = list(dict.fromkeys(conv(r["x"]) for r in rs))
    ys = list(dict.fromkeys(convy(r["y"]) for r in rs))
    cell = {(conv(r["x"]), convy(r["y"])): r for r in rs}
    return {"pair": pair, "x": {"code": xn, "label": NAMES[xn], "values": xs},
            "y": {"code": yn, "label": NAMES[yn], "values": ys},
            "margin": [[_won(float(cell[(x, y)]["engine_margin"])) for x in xs] for y in ys],
            "fail": [[_bool(cell[(x, y)]["engine_fail"]) for x in xs] for y in ys],
            "source": _rel(source)}


def plan_maps_section(d: Path, plan_codes: list[str], reference: list[dict]) -> dict:
    """세 안 각각의 지도 (D-059). 축·칸이 기존 지도와 같고, 기존 지도의 안은 칸 값까지 같아야 한다."""
    rows = _csv(d / "slices.csv")
    out = {}
    for code in plan_codes:
        mine = [r for r in rows if r["plan"] == code]
        out[code] = [_grid(mine, ref["pair"], d / "slices.csv") for ref in reference]
        for g, ref in zip(out[code], reference):
            if g["x"]["values"] != ref["x"]["values"] or g["y"]["values"] != ref["y"]["values"]:
                raise ConfigError(f"plan_maps {code} {g['pair']}: 축 값이 기존 지도와 다름")
    return out


def maps_section(d: Path, out_fig: Path, plan_maps: Path, plan_codes: list[str]) -> dict:
    s = _json(d / "summary.json")
    rows = _csv(d / "slices.csv")
    maps = []
    for pair, fig in PAIR_FIGURES.items():
        g = _grid(rows, pair, d / "slices.csv")
        shutil.copyfile(d / "figures" / f"map_{pair}.png", out_fig / fig)
        maps.append({**{k: v for k, v in g.items() if k != "source"},
                     "surrogate_agreement": s["slice_agreement_engine_vs_surrogate"][pair],
                     "image": f"figures/{fig}", "source": g["source"]})
    by_plan = plan_maps_section(plan_maps, plan_codes, maps)
    for m, g in zip(maps, by_plan[s["plan"]]):
        if m["margin"] != g["margin"] or m["fail"] != g["fail"]:
            raise ConfigError(f"plan_maps {s['plan']} {m['pair']}: 기존 지도와 칸 값이 다름")
    imp = sorted(s["permutation_importance_active_final"].items(), key=lambda t: -t[1])
    for name in ("learning_curve.png", "importance.png"):
        shutil.copyfile(d / "figures" / name, out_fig / name)
    return {"plan": s["plan"], "maps": maps, "by_plan": by_plan,
            "importance": [{"code": k, "label": SHORT[k], "value": v} for k, v in imp],
            "note": NOTES["maps"],
            "source": _rel(d / "summary.json")}


def rules_section(d: Path, display_depth: int) -> dict:
    s = _json(d / "summary.json")
    oat = []
    for r in _csv(d / "oat_thresholds.csv"):
        cause = r["fail_cause"] or None
        oat.append({"code": r["variable"], "label": SHORT[r["variable"]], "direction": r["direction"],
                    "base": _num(r["base"]), "end": _num(r["end"]), "fails_within_range": _bool(r["end_fail"]),
                    "threshold": _num(r["threshold"]), "first_fail_month": r["first_fail_month"] or None,
                    "cause": cause, "cause_label": CAUSES[cause] if cause else None})
    gap = [{"gap_start": r["gap_start"], "min_fail_months": int(r["min_fail_months"]) if r["min_fail_months"] else None}
           for r in _csv(d / "gap_profile.csv")]
    nearest = [{"distance": n["distance"], "changes": n["changes"], "first_fail_month": n["first_fail_month"],
                "cause": n["fail_cause"], "cause_label": CAUSES[n["fail_cause"]],
                "recent_event": n["recent_event"], "margin": _won(n["margin"])} for n in s["nearest"]]
    tree = _json(d / "rules.json")[str(display_depth)]
    return {"plan": s["plan"], "base_margin": _won(s["base_margin"]),
            "one_at_a_time": oat, "gap_profile": gap, "nearest": nearest, "search_compare": s["search_compare"],
            "rules": {"depth": display_depth,
                      "items": [{"text": r["text"], "predict_fail": r["predict_fail"], "n": r["n"],
                                 "fail_share": r["fail_share"]} for r in tree]},
            "fidelity": s["fidelity"], "test_n": s["test_n"], "test_fail_share": s["test_fail_share"],
            "note": NOTES["thresholds"], "source": _rel(d / "summary.json")}


def compare_section(d: Path, out_fig: Path) -> dict:
    s = _json(d / "summary.json")
    budgets = [str(b) for b in s["budgets"]]
    values = {m: {b: {k: s["by_method"][m][b][k] for k, *_ in METRICS} for b in budgets} for m, _ in METHODS}
    ai_worse = []   # AI 능동 탐색이 평균에서 다른 두 방법 중 하나보다 못한 칸 (부록·화면에서 숨기지 않기 위해)
    for b in budgets:
        for k, label, better, _ in METRICS:
            a = values["active"][b][k]["mean"]
            for m, mlabel in METHODS[1:]:
                o = values[m][b][k]["mean"]
                if (a < o) if better == "high" else (a > o):
                    overlap = not (values["active"][b][k]["max"] < values[m][b][k]["min"]
                                   or values[m][b][k]["max"] < values["active"][b][k]["min"])
                    ai_worse.append({"budget": int(b), "metric": k, "metric_label": label, "versus": m,
                                     "versus_label": mlabel, "active_mean": a, "other_mean": o,
                                     "ranges_overlap": overlap})
    shutil.copyfile(d / "figures" / "compare_curve.png", out_fig / "compare_curve.png")
    return {"plan": s["plan"], "budgets": [int(b) for b in budgets], "repeats": s["repeats"], "test_n": s["test_n"],
            "test_fail_share": s["test_fail_share"], "test_near_n": s["test_near_n"],
            "methods": [{"code": m, "label": l} for m, l in METHODS],
            "metrics": [{"code": k, "label": l, "better": b, "unit": u} for k, l, b, u in METRICS],
            "values": values, "one_at_a_time": s["oat"], "engine_calls": s["engine_calls"], "ai_worse": ai_worse,
            "image": "figures/compare_curve.png", "note": NOTES["compare"], "source": _rel(d / "summary.json")}


def build(out: Path = OUT, manifest: Path = MANIFEST) -> dict:
    runs = load_manifest(manifest)
    exp = load_yaml(ROOT / "ai" / "experiment.yaml")
    fig = out / "figures"
    if fig.exists():
        shutil.rmtree(fig)
    fig.mkdir(parents=True)
    plan_codes = list(exp["plans"])
    results = {
        "results_version": RESULTS_VERSION, "notice": NOTICE,
        "failure_definition": f"은퇴 전 월말 현금 < {exp['failure']['cash_floor']:,}원인 달이 있으면 계획이 깨진 것으로 본다",
        "range_note": "흔들 범위 8개는 모두 미확인 팀 가정(AI 제안)이다. 비율은 이 범위 안의 비율이지 확률이 아니다",
        "variables": [{"code": n, "label": NAMES[n], "short_label": SHORT[n], "low": v["low"], "high": v["high"],
                       "source_text": v["source"], "source_status": "unverified"} for n, v in load_space().items()],
        "plans": plans_section(plan_codes),
        "stress_map": stress_section(runs["stress_map"]),
        "maps": maps_section(runs["active"], fig, runs["plan_maps"], plan_codes),
        "thresholds": rules_section(runs["rules"], exp["rules"]["display_depth"]),
        "compare": compare_section(runs["compare"], fig),
        "meta": {"generated_at": datetime.now(KST).isoformat(timespec="seconds"), "engine_version": ENGINE_VERSION,
                 "stress_space_version": SPACE_VERSION, "git_commit": git_commit(), "git_dirty": git_dirty(),
                 "manifest": _rel(manifest) if manifest.is_relative_to(ROOT) else str(manifest),
                 "input_sha256": {n: _sha(p) for n, p in CHECKED.items()}, "runs": _source_meta(runs)},
    }
    (out / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return results


def main() -> None:
    p = argparse.ArgumentParser(description="결과 웹 데이터 생성 (app/manifest.yaml → app/static-data/)")
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    r = build(args.out)
    print(f"{args.out / 'results.json'}: 세 안 {len(r['plans'])} · 지도 {len(r['maps']['maps'])} · "
          f"AI가 못한 칸 {len(r['compare']['ai_worse'])} · 그림 {len(list((args.out / 'figures').iterdir()))}")


if __name__ == "__main__":
    main()
