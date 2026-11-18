"""계획 붕괴 지도 3단계: 점검 규칙(③)·한 변수씩 민감도 임계값·가장 가까운 붕괴 조건(②) (DECISIONS D-027).

사용법:
    python -m ai.run_rules
    python -m ai.run_rules --quick     # 작은 설정으로 동작만 확인

runs/YYYYMMDD_HHMMSS_ai_rules/ 에
  - report.md          사람이 읽는 요약 (규칙·충실도·임계값·가장 가까운 붕괴 조건)
  - fidelity.csv       판정 방법별(결정나무 깊이·한 변수씩 민감도) 평가 표본 충실도
  - rules.json         깊이별 규칙
  - oat_thresholds.csv / gap_profile.csv   한 변수씩 바꿀 때 처음 실패하는 값 (엔진)
  - search_compare.csv 같은 엔진 예산에서 실패 조건 찾기: 대리모형 안내 vs 거리순 vs 무작위
  - nearest.csv        보고하는 가장 가까운 붕괴 조건 (엔진 확인값)
  - summary.json / meta.json
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from ai import describe
from ai.nearest import (bisect_line, distance, gap_profile, local_sample, oat_predict, oat_thresholds,
                        search, simplify)
from ai.rules import fidelity, fit_tree, tree_rules
from ai.run_active import Engine
from ai.run_stress import EXPERIMENT, sha256
from ai.space import SPACE, base_point, check_paths, features, load_space, random_sample
from ai.surrogate import Committee, to_t
from model.cashflow import ENGINE_VERSION
from model.config import ASSUMPTIONS, ROOT, load_scenario, load_yaml
from run import git_commit, git_dirty, write_csv

QUICK_RULES = {"train_n": 150, "depths": [2, 3], "display_depth": 2, "min_leaf": 10}
QUICK_NEAREST = {"pool_n": 300, "local_n": 300, "verify_budget": 30, "top_k": 2, "bisect_steps": 4, "oat_steps": 4}
QUICK_TEST_N = 100


def changes(space: dict, x0: dict, x: dict) -> list[dict]:
    """기본 가정에서 바뀐 변수 (변화가 범위 폭의 1% 이상인 것), 변화 큰 순."""
    out = []
    for n, v in space.items():
        if v["kind"] == "month":
            continue
        rel = (float(x[n]) - float(x0[n])) / (v["high"] - v["low"])
        if abs(rel) >= 0.01:
            out.append({"variable": n, "from": x0[n], "to": x[n], "rel": rel})
    if float(x["gap_months"]) > 0:
        out.append({"variable": "gap_start", "from": None, "to": x["gap_start"], "rel": 0.0})
    return sorted(out, key=lambda c: -abs(c["rel"]))


def change_text(cs: list[dict]) -> str:
    parts = []
    for c in cs:
        if c["variable"] == "gap_start":
            parts.append(f"공백 시작 {c['to']}")
        else:
            parts.append(f"{describe.SHORT[c['variable']]} {describe.value(c['variable'], c['from'])}"
                         f"→{describe.value(c['variable'], c['to'])}")
    return ", ".join(parts)


def run(quick: bool = False, runs_dir: Path | None = None, stamp: str | None = None,
        experiment: Path = EXPERIMENT, space_path: Path = SPACE) -> Path:
    t0 = time.time()
    exp = load_yaml(experiment)
    R = {**exp["rules"], **(QUICK_RULES if quick else {})}
    N = {**exp["nearest"], **(QUICK_NEAREST if quick else {})}
    test_n = QUICK_TEST_N if quick else exp["active"]["test_n"]
    space = load_space(space_path)
    names = list(space)
    cfg = load_scenario(R["plan"])[0]
    check_paths(space, cfg)
    floor, seed = exp["failure"]["cash_floor"], exp["seed"]

    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    out = (runs_dir or ROOT / "runs") / f"{stamp}_ai_rules"
    out.mkdir(parents=True)                       # 이미 있으면 오류 → 덮어쓰지 않음 (AGENTS.md 7장)

    engine = Engine(cfg, space, floor, exp["active"]["margin_from"])
    x0 = base_point(space, cfg)
    r0 = engine(x0)
    assert not r0["fail"], "기본 가정에서 이미 실패 — 가장 가까운 붕괴 조건을 정의할 수 없음"

    def labelled(n, s):
        xs = random_sample(space, n, s)
        rs = [engine(x) for x in xs]
        return xs, rs, np.array([features(space, x) for x in xs]), np.array([r["fail"] for r in rs])
    train_x, train_r, X_tr, f_tr = labelled(R["train_n"], seed + 3)
    test_x, test_r, X_te, f_te = labelled(test_n, seed + 2)
    calls = {"train_test": engine.calls}

    # ③ 점검 규칙
    fid, rules_by_depth = [], {}
    for d in R["depths"]:
        tree = fit_tree(X_tr, f_tr, d, R["min_leaf"], seed)
        rs = tree_rules(tree, names, space)
        rules_by_depth[d] = rs
        fid.append({"method": f"결정나무 깊이 {d}", "depth": d, "leaves": len(rs),
                    **fidelity(tree.predict(X_te), f_te)})

    # 한 변수씩 민감도 (기준선)
    c0 = engine.calls
    oat = oat_thresholds(engine, space, x0, N["oat_steps"])
    prof = gap_profile(engine, space, x0)
    calls["oat"] = engine.calls - c0
    fid.append({"method": "한 변수씩 민감도", "depth": None, "leaves": None,
                **fidelity([oat_predict(oat, prof, x) for x in test_x], f_te)})

    # ② 가장 가까운 붕괴 조건
    cands = random_sample(space, N["pool_n"], seed + 4) + local_sample(space, x0, N["local_n"], N["local_scale"], seed + 5)
    dist = np.array([distance(space, x0, x) for x in cands])
    model = Committee(seed).fit(X_tr, np.array([r["margin"] for r in train_r]))
    mean_t, _ = model.predict(np.array([features(space, x) for x in cands]))
    pred_fail = mean_t < to_t(floor)
    by_dist = np.argsort(dist, kind="stable")
    orders = {"대리모형 안내(예측 실패 중 가까운 순)": np.concatenate([by_dist[pred_fail[by_dist]], by_dist[~pred_fail[by_dist]]]),
              "거리순(대리모형 없음)": by_dist,
              "무작위": np.random.default_rng(seed).permutation(len(cands))}
    compare, results = [], {}
    for name, order in orders.items():
        c0 = engine.calls
        res = search(engine, space, x0, cands, order, N["verify_budget"])
        results[name] = res
        compare.append({"method": name, "engine_calls": engine.calls - c0, "fail_found": res["n_fail"],
                        "best_distance": res["best_distance"]})
    calls["search"] = sum(c["engine_calls"] for c in compare)

    ai_found = sorted(results["대리모형 안내(예측 실패 중 가까운 순)"]["found"], key=lambda f: f["distance"])
    picked = []
    for f in ai_found:
        x = cands[f["i"]]
        if all(distance(space, x, cands[p["i"]]) >= N["min_separation"] for p in picked):
            picked.append(f)
        if len(picked) == N["top_k"]:
            break
    c0 = engine.calls
    nearest = []
    for f in picked:
        xb, rb, _ = bisect_line(engine, space, x0, cands[f["i"]], N["bisect_steps"])
        d_bisect = distance(space, x0, xb)
        xb, rb, _ = simplify(engine, space, x0, xb)
        cs = changes(space, x0, xb)
        nearest.append({"distance_found": f["distance"], "distance_bisect": d_bisect,
                        "distance": distance(space, x0, xb), "n_changed": len([c for c in cs if c["variable"] != "gap_start"]), **xb,
                        "fail": rb["fail"], "fail_type": rb["fail_type"], "fail_cause": rb["fail_cause"],
                        "recent_event": rb["recent_event"], "first_fail_month": rb["first_fail_month"],
                        "margin": rb["margin"], "changes": change_text(cs)})
    calls["bisect_simplify"] = engine.calls - c0
    assert all(n["fail"] for n in nearest)        # 내보내는 조건은 모두 엔진으로 실패 확인

    # 저장
    write_csv(out / "fidelity.csv", fid)
    (out / "rules.json").write_text(json.dumps({str(d): rs for d, rs in rules_by_depth.items()}, ensure_ascii=False,
                                               indent=2), encoding="utf-8")
    write_csv(out / "oat_thresholds.csv", oat)
    write_csv(out / "gap_profile.csv", prof)
    write_csv(out / "search_compare.csv", compare)
    write_csv(out / "nearest.csv", nearest)
    summary = {"plan": R["plan"], "base_margin": r0["margin"], "test_n": test_n,
               "test_fail_share": float(f_te.mean()), "fidelity": fid, "search_compare": compare,
               "nearest": [{k: n[k] for k in ("distance", "changes", "fail_cause", "recent_event", "first_fail_month", "margin")}
                           for n in nearest],
               "note": "모든 조건·숫자는 엔진 결과. 범위는 미확인 임시값(D-025), 확률이 아님"}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text(report(R, fid, rules_by_depth[R["display_depth"]], oat, prof, compare, nearest,
                                          r0, test_n, f_te), encoding="utf-8")
    shutil.copy(experiment, out / "experiment.yaml")
    shutil.copy(space_path, out / "stress_space.yaml")
    meta = {"run_at": stamp, "quick": quick, "rules": R, "nearest": N, "seed": seed, "engine_calls": engine.calls,
            "calls_by_part": calls, "seconds": round(time.time() - t0, 1), "git_commit": git_commit(),
            "git_dirty": git_dirty(), "engine_version": ENGINE_VERSION,
            "sha256": {"base.yaml": sha256(ASSUMPTIONS), "experiment.yaml": sha256(experiment),
                       "stress_space.yaml": sha256(space_path)},
            "note": "시험 입력 기반 모의 결과이며 예측이 아니다. 범위는 미확인 임시값(D-025)"}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[점검 규칙·가장 가까운 붕괴 조건] 엔진 {engine.calls}회, {meta['seconds']}초 → "
          f"{out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return out


def cause_text(r: dict) -> str:
    text = describe.CAUSES[r["fail_cause"]]
    return f"{text} — 직전 {describe.CAUSES[r['recent_event']]}" if r.get("recent_event") else text


def _pct(v) -> str:
    return "-" if v is None else f"{v * 100:.1f}%"


def report(R, fid, rules, oat, prof, compare, nearest, r0, test_n, f_te) -> str:
    L = ["# 계획 붕괴 지도 — 점검 규칙과 가장 가까운 붕괴 조건 (02 기본 제안)", "",
         "> 모든 숫자는 현금흐름 엔진 결과. 흔들 범위는 미확인 임시값(D-025)이고 비율은 확률이 아니다.", "",
         f"기본 가정: 2027-01 이후 은퇴 전 최저 현금 {describe.won(r0['margin'])}, 실패 없음. "
         f"평가 표본 {test_n}개 중 실패 {f_te.mean() * 100:.1f}%.", "",
         "## 1. 판정 방법별 충실도 (평가 표본, 엔진과 같은 판정 비율)", "",
         "| 방법 | 규칙 수 | 정확도 | 실패를 놓친 비율 | 거짓 경보 비율 |", "|---|---|---|---|---|"]
    for f in fid:
        L.append(f"| {f['method']} | {f['leaves'] or '-'} | {_pct(f['accuracy'])} | {_pct(f['missed_fail_rate'])} | "
                 f"{_pct(f['false_alarm_rate'])} |")
    L += ["", f"## 2. 점검 규칙 (결정나무 깊이 {R['display_depth']}, 실패 비율 높은 순)", "",
          "| 조건 | 판정 | 학습 표본 수 | 그 안의 실패 비율 |", "|---|---|---|---|"]
    for r in rules:
        L.append(f"| {r['text']} | {'재검토' if r['predict_fail'] else '유지'} | {r['n']} | {_pct(r['fail_share'])} |")
    L += ["", "## 3. 한 변수씩 바꿀 때 처음 실패하는 값 (나머지는 기본값)", "",
          "| 변수 | 방향 | 기본값 | 처음 실패하는 값 | 실패 원인 (처음 실패한 달) |", "|---|---|---|---|---|"]
    for t in oat:
        thr = "범위 안에서 실패 없음" if t["threshold"] is None else describe.value(t["variable"], t["threshold"])
        when = "-" if t["threshold"] is None else f"{cause_text(t)} ({t['first_fail_month']})"
        L.append(f"| {describe.SHORT[t['variable']]} | {'낮아짐' if t['direction'] == 'low' else '높아짐'} | "
                 f"{describe.value(t['variable'], t['base'])} | {thr} | {when} |")
    fails = [p for p in prof if p["min_fail_months"] is not None]
    if fails:
        shortest = min(p["min_fail_months"] for p in fails)
        at = [p["gap_start"] for p in fails if p["min_fail_months"] == shortest]
        L += ["", f"소득 공백: 시작월 {len(prof)}개 중 {len(fails)}개에서 12개월 안에 실패. 가장 짧게는 "
                  f"{shortest}개월 공백으로 실패 (시작월 {at[0]}~{at[-1]} 중 {len(at)}개). 전체는 gap_profile.csv."]
    L += ["", "## 4. 실패 조건 찾기: 같은 엔진 예산 비교", "",
          "| 방법 | 엔진 호출 | 찾은 실패 조건 | 가장 가까운 실패 거리 |", "|---|---|---|---|"]
    for c in compare:
        bd = "-" if c["best_distance"] is None else f"{c['best_distance']:.3f}"
        L.append(f"| {c['method']} | {c['engine_calls']} | {c['fail_found']} | {bd} |")
    L += ["", "거리 = 변수별 변화량 ÷ 범위 폭의 제곱합 제곱근(공백 시작월 제외). 이분법으로 당기기 전 값.", "",
          "## 5. 기본 가정에서 가장 가까운 붕괴 조건 (엔진으로 실패 확인)", "",
          "찾은 조건을 기본 가정 쪽으로 이분법으로 당긴 뒤, 작은 변화부터 기본값으로 되돌려도 실패하면 되돌렸다.", "",
          "| # | 거리 | 바뀐 가정 (기본 → 붕괴) | 실패 원인 (처음 실패한 달) | 최저 현금 |", "|---|---|---|---|---|"]
    for i, n in enumerate(nearest, 1):
        L.append(f"| {i} | {n['distance']:.3f} | {n['changes']} | {cause_text(n)} "
                 f"({n['first_fail_month']}) | {describe.won(n['margin'])} |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    run(ap.parse_args().quick)
