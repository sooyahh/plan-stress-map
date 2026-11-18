"""점검 규칙 (결정표 ③): 엔진 결과로 얕은 결정나무를 학습해 "이런 조건이면 재검토" 규칙 몇 줄로 요약한다.

규칙은 엔진 참값(실패 여부)을 직접 학습한다. 대리모형을 거치지 않으므로 규칙의 오차 = 요약 오차다.
충실도(fidelity) = 학습에 안 쓴 평가 표본에서 규칙 판정이 엔진 판정과 같은 비율.
"""
from __future__ import annotations

import numpy as np
from sklearn.tree import DecisionTreeClassifier

from ai import describe


def fit_tree(X: np.ndarray, fail: np.ndarray, depth: int, min_leaf: int, seed: int) -> DecisionTreeClassifier:
    return DecisionTreeClassifier(max_depth=depth, min_samples_leaf=min_leaf, random_state=seed).fit(X, fail)


def fidelity(pred_fail: np.ndarray, true_fail: np.ndarray) -> dict:
    pred_fail, true_fail = np.asarray(pred_fail, bool), np.asarray(true_fail, bool)
    return {"accuracy": float((pred_fail == true_fail).mean()),
            "missed_fail_rate": float((~pred_fail & true_fail).sum() / true_fail.sum()) if true_fail.any() else None,
            "false_alarm_rate": float((pred_fail & ~true_fail).sum() / (~true_fail).sum()) if (~true_fail).any() else None}


def _month(idx: float) -> str:
    y, m = divmod(int(np.floor(idx)) - 1, 12)
    return f"{y}-{m + 1:02d}"


def tree_rules(tree: DecisionTreeClassifier, names: list[str], space: dict) -> list[dict]:
    """잎마다 {조건: {변수: [하한(초과), 상한(이하)]}, 판정, 표본 수, 실패 비율}. 실패 비율 높은 순."""
    t = tree.tree_
    fail_col = list(tree.classes_).index(True)
    out = []

    def walk(node: int, bounds: dict) -> None:
        if t.children_left[node] == -1:
            v = t.value[node][0]
            share = float(v[fail_col] / v.sum())
            out.append({"bounds": bounds, "predict_fail": share >= 0.5, "n": int(t.n_node_samples[node]),
                        "fail_share": share})
            return
        name, thr = names[t.feature[node]], float(t.threshold[node])
        lo, hi = bounds.get(name, [None, None])
        walk(t.children_left[node], {**bounds, name: [lo, thr if hi is None else min(hi, thr)]})
        walk(t.children_right[node], {**bounds, name: [thr if lo is None else max(lo, thr), hi]})

    walk(0, {})
    for r in out:
        r["text"] = rule_text(r["bounds"], space)
    return sorted(out, key=lambda r: -r["fail_share"])


def _fmt(name: str, v: float, space: dict) -> str:
    if space[name]["kind"] == "month":
        return _month(v)
    if space[name]["kind"] == "int":
        return f"{np.floor(v):.0f}개월"
    return describe.value(name, v)


def rule_text(bounds: dict, space: dict) -> str:
    parts = []
    for name, (lo, hi) in bounds.items():
        label = describe.SHORT[name]
        if space[name]["kind"] == "int":           # 정수 변수: 경계를 정수로 ("≤ 3.5" → "≤ 3개월", "> 3.5" → "≥ 4개월")
            lo_s = None if lo is None else f"{np.floor(lo) + 1:.0f}개월"
            hi_s = None if hi is None else f"{np.floor(hi):.0f}개월"
            if lo_s and hi_s:
                parts.append(f"{label} {lo_s}~{hi_s}")
            elif lo_s:
                parts.append(f"{label} {lo_s} 이상")
            else:
                parts.append(f"{label} {hi_s} 이하")
            continue
        if lo is not None and hi is not None:
            parts.append(f"{_fmt(name, lo, space)} < {label} ≤ {_fmt(name, hi, space)}")
        elif lo is not None:
            parts.append(f"{label} > {_fmt(name, lo, space)}")
        else:
            parts.append(f"{label} ≤ {_fmt(name, hi, space)}")
    return " 그리고 ".join(parts) if parts else "(모든 조건)"
