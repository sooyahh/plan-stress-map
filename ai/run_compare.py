"""계획 붕괴 지도 4단계: 같은 엔진 호출 예산에서 무작위·LHS·AI 능동 탐색 비교 + 한 변수씩 기준선 (DECISIONS D-032).

사용법:
    python -m ai.run_compare
    python -m ai.run_compare --quick     # 작은 설정으로 동작만 확인

세 방법(무작위·LHS·능동)은 같은 대리모형 위원회(surrogate.Committee)로 학습하고,
어느 방법의 학습에도 쓰지 않은 평가 표본(seed + 2, 2단계와 같음)에서 surrogate.evaluate 지표로 비교한다.
무작위·능동은 2단계와 같은 후보(seed + 1)·같은 반복 시드를 쓰고 예산이 누적이다(800회 안의 처음 100회 = 100회 결과).
LHS는 예산마다 따로 뽑는다(누적 아님). 한 변수씩 바꾸기는 3단계 oat_thresholds·oat_predict 그대로이며 엔진 호출 수를 따로 적는다.

runs/YYYYMMDD_HHMMSS_ai_compare/ 에
  - curve.csv            방법 × 반복 × 예산별 평가 지표 (+ 한 변수씩 한 줄)
  - summary.json         방법 × 예산별 평균·최저·최고, 한 변수씩 결과, 엔진 호출 수
  - report.md            사람이 읽는 비교표
  - figures/compare_curve.png
  - experiment.yaml / stress_space.yaml (사용한 설정 사본), meta.json
결과가 AI에 불리해도 그대로 적는다. 반복이 3번뿐이라 차이는 "최저~최고 범위가 겹치는가"로만 본다.
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from ai.figures import plt
from ai.nearest import gap_profile, oat_predict, oat_thresholds
from ai.run_active import Engine, check_settings
from ai.run_stress import EXPERIMENT, sha256
from ai.sampling import lhs_sample
from ai.space import SPACE, base_point, check_paths, features, load_space, random_sample
from ai.surrogate import Committee, active_search, evaluate, random_search
from model.cashflow import ENGINE_VERSION
from model.config import ASSUMPTIONS, ROOT, load_scenario, load_yaml
from run import git_commit, git_dirty, write_csv

QUICK = {"budgets": [40, 60], "repeats": 1}
QUICK_ACTIVE = {"pool_n": 300, "test_n": 200, "n_init": 20, "batch": 10}
QUICK_OAT_STEPS = 4
METHODS = ("random", "lhs", "active")
NAMES = {"random": "무작위", "lhs": "LHS(라틴 하이퍼큐브)", "active": "AI 능동 탐색", "oat": "한 변수씩 바꾸기"}
COLORS = {"random": "#64748b", "lhs": "#2563eb", "active": "#c2410c", "oat": "#111827"}
KEYS = ("accuracy", "near_accuracy", "missed_fail_rate", "false_alarm_rate", "mae_won", "fail_found")
# 높을수록 좋은 지표(True)와 낮을수록 좋은 지표(False)
HIGHER_BETTER = {"accuracy": True, "near_accuracy": True, "missed_fail_rate": False, "false_alarm_rate": False,
                 "mae_won": False, "fail_found": True}
TITLES = {"accuracy": "정확도", "near_accuracy": "경계 근처 정확도", "missed_fail_rate": "놓친 실패 비율",
          "false_alarm_rate": "헛경보 비율", "mae_won": "최저 현금 예측 오차(평균)", "fail_found": "찾은 실패 수"}


def classify(pred_fail, y_true: np.ndarray, floor: float, near: float) -> dict:
    """실패 여부만 내는 판정(한 변수씩)의 지표. evaluate와 같은 키, 금액 예측이 없어 mae_won은 None."""
    pf, tf = np.asarray(pred_fail, dtype=bool), y_true < floor
    m = np.abs(y_true - floor) < near
    return {"accuracy": float((pf == tf).mean()), "mae_won": None,
            "missed_fail_rate": float((~pf & tf).sum() / tf.sum()) if tf.any() else None,
            "false_alarm_rate": float((pf & ~tf).sum() / (~tf).sum()) if (~tf).any() else None,
            "near_n": int(m.sum()), "near_accuracy": float((pf[m] == tf[m]).mean()) if m.any() else None}


def stats(curve: list[dict], method: str, budget: int, key: str) -> dict | None:
    vals = [r[key] for r in curve if r["method"] == method and r["budget"] == budget and r[key] is not None]
    if not vals:
        return None
    return {"mean": float(np.mean(vals)), "min": float(np.min(vals)), "max": float(np.max(vals)), "n": len(vals)}


def run(quick: bool = False, runs_dir: Path | None = None, stamp: str | None = None,
        experiment: Path = EXPERIMENT, space_path: Path = SPACE) -> Path:
    t0 = time.time()
    exp = load_yaml(experiment)
    C = {**exp["compare"], **(QUICK if quick else {})}
    a = {**exp["active"], **(QUICK_ACTIVE if quick else {}), "checkpoints": C["budgets"]}
    check_settings(a)
    oat_steps = QUICK_OAT_STEPS if quick else exp["nearest"]["oat_steps"]
    space = load_space(space_path)
    cfg = load_scenario(C["plan"])[0]
    check_paths(space, cfg)
    floor, seed, budgets = exp["failure"]["cash_floor"], exp["seed"], C["budgets"]

    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    out = (runs_dir or ROOT / "runs") / f"{stamp}_ai_compare"
    out.mkdir(parents=True)                       # 이미 있으면 오류 → 덮어쓰지 않음 (AGENTS.md 7장)
    (out / "figures").mkdir()

    engine = Engine(cfg, space, floor, a["margin_from"])
    test_x = random_sample(space, a["test_n"], seed + 2)
    y_test = np.array([engine(x)["margin"] for x in test_x])
    X_test = np.array([features(space, x) for x in test_x])
    calls = {"test": engine.calls, "random": 0, "lhs": 0, "active": 0}
    pool_x = random_sample(space, a["pool_n"], seed + 1)
    pool = np.array([features(space, x) for x in pool_x])

    curve = []
    for rep in range(C["repeats"]):
        rseed = seed + 100 + rep                   # 2단계와 같은 반복 시드
        label_fn = lambda i: engine(pool_x[i])["margin"]
        for method in METHODS:
            c0 = engine.calls
            if method == "active":
                res = active_search(label_fn, pool, max(budgets), a["n_init"], a["batch"], floor,
                                    a["straddle_k"], rseed, budgets)
                runs = {n: (res["models"][n], res["y"][:n]) for n in budgets}
            elif method == "random":
                res = random_search(label_fn, pool, rseed, budgets)
                runs = {n: (res["models"][n], res["y"][:n]) for n in budgets}
            else:
                runs = {}
                for n in budgets:
                    xs = lhs_sample(space, n, seed + C["lhs_seed"] + 1000 * rep + n)
                    y = [engine(x)["margin"] for x in xs]
                    runs[n] = (Committee(rseed).fit(np.array([features(space, x) for x in xs]), np.array(y)), y)
            used = engine.calls - c0
            assert used == (sum(budgets) if method == "lhs" else max(budgets))     # 예산별로 같은 호출 수
            calls[method] += used
            for n, (model, y) in runs.items():
                assert len(y) == n
                curve.append({"method": method, "repeat": rep, "budget": n, "engine_calls": n,
                              "fail_found": int(sum(v < floor for v in y)),
                              **evaluate(model, X_test, y_test, floor, a["near_won"])})

    # 한 변수씩 바꾸기 (3단계 기준선). 엔진 호출 수가 정해져 있지 않아 따로 적는다
    found = []

    def oat_engine(x):
        r = engine(x)
        found.append(r["fail"])
        return r
    c0 = engine.calls
    x0 = base_point(space, cfg)
    thr = oat_thresholds(oat_engine, space, x0, oat_steps)
    prof = gap_profile(oat_engine, space, x0)
    calls["oat"] = engine.calls - c0
    oat_row = {"method": "oat", "repeat": 0, "budget": calls["oat"], "engine_calls": calls["oat"],
               "fail_found": int(sum(found)),
               **classify([oat_predict(thr, prof, x) for x in test_x], y_test, floor, a["near_won"])}
    curve.append(oat_row)
    write_csv(out / "curve.csv", curve)

    summary = {
        "plan": C["plan"], "test_n": a["test_n"], "test_fail_share": float((y_test < floor).mean()),
        "test_near_n": int((np.abs(y_test - floor) < a["near_won"]).sum()), "budgets": budgets,
        "repeats": C["repeats"],
        "by_method": {m: {n: {k: stats(curve, m, n, k) for k in KEYS} for n in budgets} for m in METHODS},
        "oat": oat_row, "engine_calls": calls,
        "note": "평가 표본은 어느 방법의 학습에도 쓰지 않은 엔진 결과. 범위는 미확인 임시값(D-025), 비율은 확률이 아님",
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text(report(summary), encoding="utf-8")
    compare_curves(curve, budgets, out / "figures" / "compare_curve.png")

    shutil.copy(experiment, out / "experiment.yaml")
    shutil.copy(space_path, out / "stress_space.yaml")
    meta = {"run_at": stamp, "quick": quick, "compare": C, "active_settings": a, "oat_steps": oat_steps,
            "seed": seed, "lhs_seed_rule": "seed + compare.lhs_seed + 1000 × 반복 + 예산",
            "engine_calls": engine.calls, "calls_by_part": calls, "seconds": round(time.time() - t0, 1),
            "git_commit": git_commit(), "git_dirty": git_dirty(), "engine_version": ENGINE_VERSION,
            "sha256": {"base.yaml": sha256(ASSUMPTIONS), "experiment.yaml": sha256(experiment),
                       "stress_space.yaml": sha256(space_path)},
            "note": "시험 입력 기반 모의 결과이며 예측이 아니다. 범위는 미확인 임시값(D-025)"}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[같은 예산 비교] 엔진 {engine.calls}회, {meta['seconds']}초 → "
          f"{out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")
    return out


def _fmt(key: str, v) -> str:
    if v is None:
        return "-"
    if key == "mae_won":
        return f"{v / 10_000:,.0f}만"
    if key == "fail_found":
        return f"{v:,.0f}"
    return f"{v * 100:.1f}%"


def _cell(key: str, s: dict | None) -> str:
    if s is None:
        return "-"
    if s["n"] == 1 or s["min"] == s["max"]:
        return _fmt(key, s["mean"])
    return f"{_fmt(key, s['mean'])} ({_fmt(key, s['min'])}~{_fmt(key, s['max'])})"


def verdict(by: dict, budget: int, key: str) -> str:
    """능동 탐색과 나머지 두 방법의 비교 한 줄: 평균 순위와 3번 반복 범위가 겹치는지."""
    s = {m: by[m][budget][key] for m in METHODS}
    if any(v is None for v in s.values()):
        return "-"
    hb = HIGHER_BETTER[key]
    best = max(METHODS, key=lambda m: s[m]["mean"] if hb else -s[m]["mean"])
    parts = []
    for m in ("random", "lhs"):
        act, oth = s["active"], s[m]
        if act["mean"] == oth["mean"]:
            word = f"{NAMES[m]}와 같음"
        else:
            better = act["mean"] > oth["mean"] if hb else act["mean"] < oth["mean"]
            word = f"{NAMES[m]}보다 {'나음' if better else '못함'}"
        if min(act["n"], oth["n"]) < 2:
            spread = "반복 1번이라 범위 판단 불가"
        else:
            spread = "범위 안 겹침" if act["min"] > oth["max"] or act["max"] < oth["min"] else "범위 겹침"
        parts.append(f"{word}({spread})")
    return f"평균 1위 {NAMES[best]}. 능동: " + ", ".join(parts)


def report(s: dict) -> str:
    by, budgets, oat = s["by_method"], s["budgets"], s["oat"]
    L = [f"# 계획 붕괴 지도 — 같은 엔진 호출 예산 비교 ({s['plan']})", "",
         "> 모든 숫자는 현금흐름 엔진 결과로 채점했다. 흔들 범위는 미확인 임시값(D-025)이고 비율은 확률이 아니다.",
         f"> 반복은 {s['repeats']}번뿐이다. 괄호는 반복의 최저~최고이며, 범위가 겹치면 차이가 우연일 수 있다.", "",
         "## 설정", "",
         f"- 평가 표본 {s['test_n']:,}개(어느 방법의 학습에도 쓰지 않음, 2단계와 같은 표본): 실패 {s['test_fail_share'] * 100:.1f}%, "
         f"경계 근처(최저 현금 ±1,000만 안) {s['test_near_n']:,}개",
         "- 무작위: 범위 안 균등 표본(2단계와 같은 후보·시드). 예산은 누적",
         "- LHS: 라틴 하이퍼큐브, 예산마다 따로 뽑음(누적 아님)",
         "- AI 능동 탐색: 2단계 straddle 그대로(처음 50개 무작위 후 25개씩 경계 근처·모형 의견 갈림 순)",
         "- 세 방법 모두 같은 대리모형 위원회(부스팅·랜덤 포레스트·엑스트라 트리)로 학습",
         f"- 한 변수씩 바꾸기: 3단계 방법 그대로, 엔진 {oat['engine_calls']:,}회(예산을 정할 수 없어 따로 표시)",
         f"- 엔진 호출 수: {', '.join(f'{NAMES.get(k, k)} {v:,}' for k, v in s['engine_calls'].items() if k != 'test')}, "
         f"평가 표본 {s['engine_calls']['test']:,}", ""]
    for i, key in enumerate(KEYS, 1):
        hb = "높을수록 좋음" if HIGHER_BETTER[key] else "낮을수록 좋음"
        L += [f"## {i}. {TITLES[key]} ({hb})", "", "| 엔진 호출 | " + " | ".join(NAMES[m] for m in METHODS) + " | 비교 |",
              "|---|" + "---|" * (len(METHODS) + 1)]
        for n in budgets:
            L.append(f"| {n} | " + " | ".join(_cell(key, by[m][n][key]) for m in METHODS) + f" | {verdict(by, n, key)} |")
        L += ["", f"한 변수씩 바꾸기(엔진 {oat['engine_calls']:,}회, 기준선): {_fmt(key, oat.get(key))}", ""]
    top = max(budgets)
    act, rnd, lhs = (by[m][top] for m in ("active", "random", "lhs"))
    L += ["## 교환 관계 (자동 계산)", "",
          f"- 엔진 {top}회에서 능동 탐색의 정확도 {_fmt('accuracy', act['accuracy']['mean'])}, "
          f"무작위 {_fmt('accuracy', rnd['accuracy']['mean'])}, LHS {_fmt('accuracy', lhs['accuracy']['mean'])}.",
          f"- 같은 예산에서 최저 현금 금액 예측 오차는 능동 {_fmt('mae_won', act['mae_won']['mean'])}, "
          f"무작위 {_fmt('mae_won', rnd['mae_won']['mean'])}, LHS {_fmt('mae_won', lhs['mae_won']['mean'])}.",
          "- 능동 탐색은 실패 경계 근처를 골라 계산하므로 경계에서 먼 조건(크게 버티거나 크게 깨지는 조건)의 금액은 덜 배운다. "
          "그래서 \"깨지나/버티나\" 판정과 \"얼마나 남나/모자라나\" 금액 예측의 순위가 다를 수 있다.",
          "- 한 변수씩 바꾸기는 금액을 예측하지 않으므로 오차 칸이 비어 있다. 판정은 다른 변수를 모두 기본값에 둔 임계값으로만 한다. "
          "찾은 실패 수에는 이분법 중 서로 거의 같은 조건이 여러 번 들어간다.",
          "", "## 읽을 때 주의", "",
          "- 평가 표본 하나(seed + 2)로만 채점했다. 다른 평가 표본·다른 범위에서는 순위가 바뀔 수 있다.",
          "- LHS는 예산마다 새로 뽑아 실제 엔진 호출 합계가 무작위·능동보다 많다. 표의 각 칸은 그 예산만 쓴 결과다.",
          "- 대리모형 성능 비교이며, 고객 계획의 결론(깨지는 조건)은 모두 엔진으로 확인한 값만 쓴다.", ""]
    return "\n".join(L)


def compare_curves(curve: list[dict], budgets: list[int], path: Path) -> None:
    fig, axes = plt.subplots(2, 3, figsize=(13, 7.2))
    oat = next(r for r in curve if r["method"] == "oat")
    for ax, key in zip(axes.flat, KEYS):
        for m in METHODS:
            vals = [[r[key] for r in curve if r["method"] == m and r["budget"] == n and r[key] is not None]
                    for n in budgets]
            scale = 1 / 10_000 if key == "mae_won" else 1
            ax.plot(budgets, [np.mean(v) * scale for v in vals], marker="o", color=COLORS[m], label=NAMES[m])
            ax.fill_between(budgets, [min(v) * scale for v in vals], [max(v) * scale for v in vals],
                            color=COLORS[m], alpha=0.15)
        if oat.get(key) is not None:
            ax.scatter([oat["engine_calls"]], [oat[key]], marker="X", s=70, color=COLORS["oat"],
                       label=f"{NAMES['oat']}", zorder=5)
        unit = " (만 원)" if key == "mae_won" else ""
        ax.set_title(f"{TITLES[key]}{unit} — {'높을수록' if HIGHER_BETTER[key] else '낮을수록'} 좋음", fontsize=10)
        ax.set_xlabel("계산기(엔진)로 계산한 횟수")
        ax.set_xscale("log")
        ax.minorticks_off()
        ax.set_xticks(budgets, [str(b) for b in budgets])
        ax.grid(alpha=0.3)
    axes.flat[0].legend(fontsize=8)
    fig.suptitle("같은 계산 횟수에서 세 가지 표본 고르는 방법 비교 (띠 = 반복의 최저~최고, X = 한 변수씩 바꾸기)",
                 fontsize=11)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    run(ap.parse_args().quick)
