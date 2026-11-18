"""가장 가까운 붕괴 조건 (결정표 ②)과 한 변수씩 바꾸는 민감도 임계값(기준선).

거리: 기본 가정 x0에서 각 변수 변화량을 범위 폭으로 나눈 값의 유클리드 거리 (DECISIONS D-027).
공백 시작월은 "충격의 크기"가 아니라 "시점"이라 거리에서 뺀다.
모든 결과 조건은 엔진(engine: 표본 → label dict)으로 확인한 것만 내보낸다.
"""
from __future__ import annotations

import math
import random

import numpy as np

from ai.space import month_label, draw
from model.cashflow import ym

TIME_VARS = {"gap_start"}


def distance(space: dict, x0: dict, x: dict) -> float:
    s = 0.0
    for n, v in space.items():
        if n in TIME_VARS:
            continue
        s += ((float(x[n]) - float(x0[n])) / (v["high"] - v["low"])) ** 2
    return math.sqrt(s)


def _cast(v: dict, value: float):
    return round(value) if v["kind"] in ("int", "won") else value


def interpolate(space: dict, x0: dict, x1: dict, lam: float) -> dict:
    """x0 → x1 직선 위의 점. 시점 변수는 x1 값을 쓴다."""
    out = {}
    for n, v in space.items():
        if v["kind"] == "month":
            out[n] = x1[n]
        else:
            out[n] = _cast(v, float(x0[n]) + lam * (float(x1[n]) - float(x0[n])))
    return out


def bisect_line(engine, space: dict, x0: dict, x1: dict, steps: int) -> tuple[dict, dict, int]:
    """x0(유지)와 x1(실패) 사이에서 처음 실패하는 점을 이분법으로 찾는다. (점, 엔진 라벨, 엔진 호출 수)."""
    lo, hi, calls = 0.0, 1.0, 0
    best_x, best_r = x1, None
    for _ in range(steps):
        mid = (lo + hi) / 2
        x = interpolate(space, x0, x1, mid)
        r = engine(x)
        calls += 1
        if r["fail"]:
            hi, best_x, best_r = mid, x, r
        else:
            lo = mid
    if best_r is None:
        best_r = engine(best_x)
        calls += 1
    return best_x, best_r, calls


def simplify(engine, space: dict, x0: dict, x: dict) -> tuple[dict, dict, int]:
    """붕괴 조건에서 작은 변화부터 하나씩 기본값으로 되돌려 보고, 여전히 실패하면 되돌린 채로 둔다.

    읽기 쉬운 조건(바뀐 가정 수가 적은 조건)을 만들기 위함. 되돌릴 때마다 엔진으로 확인한다. (점, 엔진 라벨, 호출 수)
    """
    order = sorted((n for n, v in space.items() if v["kind"] != "month" and float(x[n]) != float(x0[n])),
                   key=lambda n: abs(float(x[n]) - float(x0[n])) / (space[n]["high"] - space[n]["low"]))
    cur, r, calls = dict(x), engine(x), 1
    for n in order:
        trial = {**cur, n: x0[n]}
        rt = engine(trial)
        calls += 1
        if rt["fail"]:
            cur, r = trial, rt
    return cur, r, calls


def oat_thresholds(engine, space: dict, x0: dict, steps: int) -> list[dict]:
    """한 변수만 기본값에서 범위 끝 쪽으로 옮길 때 처음 실패하는 값 (공백 두 변수는 gap_profile).

    끝값에서도 유지되면 threshold=None. 공백이 없는 기본값에서는 재취업 비율·공백 중 지출이 아무 영향이 없다.
    """
    out = []
    for n, v in space.items():
        if n in ("gap_start", "gap_months"):
            continue
        for side in ("low", "high"):
            end = v[side]
            if float(end) == float(x0[n]):
                continue
            r_end = engine({**x0, n: end})
            row = {"variable": n, "direction": side, "base": x0[n], "end": end, "end_fail": r_end["fail"],
                   "threshold": None, "fail_type": None, "fail_cause": None, "recent_event": None,
                   "first_fail_month": None}
            if r_end["fail"]:
                lo, hi = float(x0[n]), float(end)          # lo 유지, hi 실패
                for _ in range(steps):
                    mid = _cast(v, (lo + hi) / 2)
                    if mid in (lo, hi):
                        break
                    if engine({**x0, n: mid})["fail"]:
                        hi = mid
                    else:
                        lo = mid
                r = engine({**x0, n: _cast(v, hi)})
                row.update(threshold=_cast(v, hi), fail_type=r["fail_type"], fail_cause=r["fail_cause"],
                           recent_event=r["recent_event"], first_fail_month=r["first_fail_month"])
            out.append(row)
    return out


def gap_profile(engine, space: dict, x0: dict) -> list[dict]:
    """공백 시작월마다, 나머지는 기본값일 때 실패하는 가장 짧은 공백 기간 (없으면 None)."""
    g, gm = space["gap_start"], space["gap_months"]
    rows = []
    for idx in range(ym(g["low"]), ym(g["high"]) + 1):
        s = month_label(idx)
        hi = int(gm["high"])
        if not engine({**x0, "gap_start": s, "gap_months": hi})["fail"]:
            rows.append({"gap_start": s, "min_fail_months": None})
            continue
        lo = int(x0["gap_months"])                       # 유지
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if engine({**x0, "gap_start": s, "gap_months": mid})["fail"]:
                hi = mid
            else:
                lo = mid
        rows.append({"gap_start": s, "min_fail_months": hi})
    return rows


def oat_predict(thresholds: list[dict], profile: list[dict], x: dict) -> bool:
    """한 변수씩 임계값을 넘은 변수가 하나라도 있으면 실패로 보는 판정 (설계사가 흔히 하는 민감도 분석)."""
    for t in thresholds:
        if t["threshold"] is None:
            continue
        val = float(x[t["variable"]])
        if (t["direction"] == "low" and val <= t["threshold"]) or (t["direction"] == "high" and val >= t["threshold"]):
            return True
    need = {p["gap_start"]: p["min_fail_months"] for p in profile}.get(x["gap_start"])
    return need is not None and x["gap_months"] >= need


def local_sample(space: dict, x0: dict, n: int, scale: float, seed: int) -> list[dict]:
    """기본 가정 주변 표본: 각 변수 x0 + 정규(0, scale × 범위 폭), 범위 안으로 자름. 시점은 균등."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        x = draw(space, rng)
        for k, v in space.items():
            if v["kind"] == "month":
                continue
            val = float(x0[k]) + rng.gauss(0, scale * (v["high"] - v["low"]))
            x[k] = _cast(v, min(max(val, v["low"]), v["high"]))
        out.append(x)
    return out


def search(engine, space: dict, x0: dict, cands: list[dict], order: np.ndarray, budget: int) -> dict:
    """order 순서대로 엔진으로 확인해 실패 조건을 모은다 (budget회). 가장 가까운 실패 거리를 돌려준다."""
    found, calls = [], 0
    for i in order[:budget]:
        r = engine(cands[i])
        calls += 1
        if r["fail"]:
            found.append({"i": int(i), "distance": distance(space, x0, cands[i]), **r})
    best = min((f["distance"] for f in found), default=None)
    return {"calls": calls, "found": found, "n_fail": len(found), "best_distance": best}
