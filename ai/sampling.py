"""라틴 하이퍼큐브 표본 (4단계 비교의 기준선, DECISIONS D-032).

각 변수의 범위를 n칸으로 나눠 칸마다 한 점씩 뽑는다(scipy.stats.qmc.LatinHypercube).
month·int·won 변수는 [0, 1) 값을 정수 칸 수(high − low + 1)에 맞춰 내림해 정수로 바꾼다.
그래서 실수 변수는 n칸에 정확히 하나씩, 정수 변수는 값마다 거의 같은 개수(n ÷ 칸 수 ± 2)가 들어간다.
반환 형식은 `ai.space.random_sample()`과 같다(월 'YYYY-MM', 정수, 실수).
"""
from __future__ import annotations

import math

from scipy.stats import qmc

from ai.space import month_label
from model.cashflow import ym


def lhs_sample(space: dict, n: int, seed: int) -> list[dict]:
    """라틴 하이퍼큐브 표본 n개. 같은 seed면 같은 표본."""
    U = qmc.LatinHypercube(d=len(space), seed=seed).random(n)
    out = []
    for u in U:
        x = {}
        for (name, v), t in zip(space.items(), u):
            k = v["kind"]
            if k == "float":
                x[name] = float(v["low"] + t * (v["high"] - v["low"]))    # numpy 실수 대신 파이썬 실수
                continue
            lo, hi = (ym(v["low"]), ym(v["high"])) if k == "month" else (int(v["low"]), int(v["high"]))
            i = lo + min(math.floor(t * (hi - lo + 1)), hi - lo)
            x[name] = month_label(i) if k == "month" else i
        out.append(x)
    return out
