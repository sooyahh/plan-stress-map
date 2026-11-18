"""대리모형 위원회와 능동 탐색 (결정표 ① 붕괴 지도).

대리모형은 최저 현금(margin)을 부호 있는 로그 척도 t(v) = sign(v)·log(1 + |v|/100만)로 바꿔 예측한다 (D-026).
최저 현금은 −수억 원까지 꼬리가 길어, 원 단위로 학습하면 큰 실패가 경계 근처 예측을 끌어내린다.
실패 여부는 예측 t < t(cash_floor)로 판정한다.
모형 3개(그래디언트 부스팅·랜덤 포레스트·엑스트라 트리)의 예측 평균을 쓰고, 표준편차를 불확실성으로 본다.
이 값은 다음에 엔진으로 계산할 조건을 고르는 데만 쓴다. 표시·결론은 엔진 결과로 한다.

능동 선택 규칙(straddle, t 척도): score = k × 표준편차 − |평균 − t(cash_floor)|.
경계 가까이 있거나 모형끼리 의견이 갈리는 조건을 먼저 계산한다.
"""
from __future__ import annotations

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingRegressor, RandomForestRegressor

SCALE = 1_000_000     # t 척도의 기준 금액 (100만 원)


def to_t(v):
    v = np.asarray(v, dtype=float)
    return np.sign(v) * np.log1p(np.abs(v) / SCALE)


def from_t(t):
    t = np.asarray(t, dtype=float)
    return np.sign(t) * np.expm1(np.abs(t)) * SCALE


class Committee:
    def __init__(self, seed: int, n_trees: int = 200):
        self.models = [HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, random_state=seed),
                       RandomForestRegressor(n_estimators=n_trees, min_samples_leaf=2, random_state=seed, n_jobs=-1),
                       ExtraTreesRegressor(n_estimators=n_trees, min_samples_leaf=2, random_state=seed, n_jobs=-1)]

    def fit(self, X: np.ndarray, y_won: np.ndarray) -> "Committee":
        for m in self.models:
            m.fit(X, to_t(y_won))
        return self

    def predict(self, X: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(평균, 표준편차), t 척도. 원 단위 금액은 from_t(평균)."""
        P = np.stack([m.predict(X) for m in self.models])
        return P.mean(axis=0), P.std(axis=0)


def straddle(mean_t: np.ndarray, std_t: np.ndarray, floor: float, k: float) -> np.ndarray:
    return k * std_t - np.abs(mean_t - to_t(floor))


def active_search(label_fn, pool: np.ndarray, budget: int, n_init: int, batch: int, floor: float,
                  k: float, seed: int, checkpoints: list[int]) -> dict:
    """pool(후보 조건 특징 행렬)에서 budget개를 골라 엔진(label_fn)으로 계산한다.

    label_fn(i) → 후보 i의 엔진 최저 현금(원). 처음 n_init개는 무작위, 그다음 batch개씩 straddle 상위.
    반환: chosen(고른 순서), y(엔진 값), models({체크포인트: 그때까지로 학습한 위원회}), log(선택 사유).
    """
    rng = np.random.default_rng(seed)
    order = list(rng.permutation(len(pool)))
    chosen = order[:n_init]
    y = [label_fn(i) for i in chosen]
    left = np.ones(len(pool), dtype=bool)
    left[chosen] = False
    models, log = {}, []
    while True:
        n = len(chosen)
        model = None
        if n in checkpoints or n < budget:
            model = Committee(seed).fit(pool[chosen], np.array(y))
        if n in checkpoints:
            models[n] = model
        if n >= budget:
            break
        idx = np.flatnonzero(left)
        mean, std = model.predict(pool[idx])
        s = straddle(mean, std, floor, k)
        take = idx[np.argsort(-s)[:min(batch, budget - n)]]
        for i, j in zip(take, np.argsort(-s)[:len(take)]):
            v = label_fn(int(i))
            log.append({"step": len(chosen), "candidate": int(i), "pred_won": float(from_t(mean[j])),
                        "pred_mean_t": float(mean[j]), "pred_std_t": float(std[j]), "score": float(s[j]),
                        "engine": v, "pred_fail": bool(mean[j] < to_t(floor)), "engine_fail": bool(v < floor)})
            chosen.append(int(i))
            y.append(v)
            left[i] = False
    return {"chosen": chosen, "y": y, "models": models, "log": log}


def random_search(label_fn, pool: np.ndarray, seed: int, checkpoints: list[int]) -> dict:
    """같은 예산의 무작위 기준선: pool에서 무작위 순서로 골라 체크포인트마다 같은 위원회를 학습."""
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(pool))[:max(checkpoints)]
    y = [label_fn(int(i)) for i in order]
    models = {n: Committee(seed).fit(pool[order[:n]], np.array(y[:n])) for n in checkpoints}
    return {"chosen": [int(i) for i in order], "y": y, "models": models}


def evaluate(model: Committee, X: np.ndarray, y_true: np.ndarray, floor: float, near: float) -> dict:
    """평가 표본(학습에 안 쓴 엔진 결과)에서 대리모형 성능.

    missed_fail_rate = 실제 실패 중 '유지'로 잘못 본 비율 (가장 위험한 오판).
    near_* = 엔진 최저 현금이 floor ± near 안인 경계 근처 표본만.
    """
    mean, _ = model.predict(X)
    pf, tf = mean < to_t(floor), y_true < floor
    acc = float((pf == tf).mean())
    out = {"accuracy": acc, "mae_won": float(np.abs(from_t(mean) - y_true).mean()),
           "missed_fail_rate": float((~pf & tf).sum() / tf.sum()) if tf.any() else None,
           "false_alarm_rate": float((pf & ~tf).sum() / (~tf).sum()) if (~tf).any() else None}
    m = np.abs(y_true - floor) < near
    out["near_n"] = int(m.sum())
    out["near_accuracy"] = float((pf[m] == tf[m]).mean()) if m.any() else None
    return out
