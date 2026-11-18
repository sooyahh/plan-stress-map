"""흔들 변수 공간: 읽기·검사·표본 뽑기·cfg 사본에 적용 (ai/stress_space.yaml, 결정표 D-A2).

표본 하나 = {변수 이름: 값}. 월 변수는 'YYYY-MM' 문자열로 두고, 학습용 숫자는 `features()`가 만든다.
"""
from __future__ import annotations

import copy
import random
from pathlib import Path

from model.cashflow import ym
from model.config import ConfigError, get_path, load_yaml, set_path, validate_semantics

SPACE = Path(__file__).resolve().parent / "stress_space.yaml"
KINDS = {"month", "int", "won", "float"}


def load_space(path: Path = SPACE) -> dict:
    """{이름: 정의}. 범위·종류가 틀리면 ConfigError."""
    space = load_yaml(path)["variables"]
    for name, v in space.items():
        if v.get("kind") not in KINDS:
            raise ConfigError(f"{name}: kind는 {sorted(KINDS)} 중 하나 (입력={v.get('kind')!r})")
        lo, hi = (ym(v["low"]), ym(v["high"])) if v["kind"] == "month" else (v["low"], v["high"])
        if not lo < hi:
            raise ConfigError(f"{name}: low < high 여야 함 ({v['low']} ~ {v['high']})")
        if not v.get("source"):
            raise ConfigError(f"{name}: source(범위 근거 또는 '미확인') 칸이 비어 있음 (D-A3)")
        if "plus" in v and (v["plus"] not in space or v["plus"] == name or "plus" in space[v["plus"]]):
            raise ConfigError(f"{name}: plus는 plus가 없는 다른 변수 이름이어야 함 (입력={v['plus']!r})")
        if not isinstance(v.get("follow", []), list):
            raise ConfigError(f"{name}: follow는 경로 목록이어야 함")
    return space


def check_paths(space: dict, cfg: dict) -> None:
    """모든 path가 cfg(base 병합 결과)에 이미 있는 키인지. 오타가 조용히 무시되는 것을 막는다."""
    for v in space.values():
        get_path(cfg, v["path"])
        for f in v.get("follow", []):
            get_path(cfg, f)


def month_label(idx: int) -> str:
    y, m = divmod(idx - 1, 12)
    return f"{y}-{m + 1:02d}"


def draw(space: dict, rng: random.Random) -> dict:
    x = {}
    for name, v in space.items():
        k = v["kind"]
        if k == "month":
            x[name] = month_label(rng.randint(ym(v["low"]), ym(v["high"])))
        elif k in ("int", "won"):
            x[name] = rng.randint(int(v["low"]), int(v["high"]))
        else:
            x[name] = rng.uniform(v["low"], v["high"])
    return x


def random_sample(space: dict, n: int, seed: int) -> list[dict]:
    """균등 무작위 표본 n개 (1단계 기준선). 같은 seed면 같은 표본."""
    rng = random.Random(seed)
    return [draw(space, rng) for _ in range(n)]


def apply(cfg: dict, space: dict, x: dict) -> dict:
    """cfg의 깊은 사본에 표본 값을 덮어쓰고 입력 검사를 다시 한다. 원본 cfg는 바꾸지 않는다.

    plus가 있으면 그 변수 값을 더해 넣고(예: 실질 소득 차이 + 물가 = 소득 증가율),
    follow 경로는 cfg 기본값의 간격을 유지한 채 함께 옮긴다(예: 배우자 소득 증가율 = 물가 − 0.5%p).
    """
    c = copy.deepcopy(cfg)
    for name, value in x.items():
        v = space[name]
        out = value + x[v["plus"]] if "plus" in v else value
        set_path(c, v["path"], out)
        for f in v.get("follow", []):
            set_path(c, f, out + (get_path(cfg, f) - get_path(cfg, v["path"])))
    validate_semantics(c)
    return c


def base_point(space: dict, cfg: dict) -> dict:
    """모든 변수를 cfg 현재 값으로 둔 표본 (= 충격 없음). 값이 없는 월 변수(공백 시작)는 범위 시작으로 둔다."""
    x = {n: get_path(cfg, v["path"]) for n, v in space.items()}
    for n, v in space.items():
        if "plus" in v:
            x[n] = get_path(cfg, v["path"]) - get_path(cfg, space[v["plus"]]["path"])
        if v["kind"] == "month" and x[n] is None:
            x[n] = str(v["low"])
    return x


def axis_values(v: dict, n: int) -> list:
    """그림용 축 값 n개 이하 (정수·월은 중복 제거)."""
    if v["kind"] == "month":
        idx = sorted({round(t) for t in _linspace(ym(v["low"]), ym(v["high"]), n)})
        return [month_label(i) for i in idx]
    vals = _linspace(v["low"], v["high"], n)
    return sorted({round(t) for t in vals}) if v["kind"] in ("int", "won") else vals


def _linspace(lo: float, hi: float, n: int) -> list[float]:
    return [lo + (hi - lo) * i / (n - 1) for i in range(n)]


def features(space: dict, x: dict) -> list[float]:
    """학습모형 입력용 숫자 벡터 (월 → 월 번호)."""
    return [float(ym(x[n])) if v["kind"] == "month" else float(x[n]) for n, v in space.items()]
