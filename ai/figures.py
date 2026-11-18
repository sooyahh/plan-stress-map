"""계획 붕괴 지도 그림 (matplotlib, 화면 없이 PNG만)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib.colors import TwoSlopeNorm  # noqa: E402

from ai.describe import NAMES, value  # noqa: E402

_have = {f.name for f in font_manager.fontManager.ttflist}
plt.rcParams["font.family"] = [f for f in ("Malgun Gothic", "AppleGothic", "NanumGothic") if f in _have] or ["DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

# 팀원(AI 비전문가)이 읽는 그림이라 전문 용어 대신 쉬운 말로 쓴다
METRICS = {"near_accuracy": "아슬아슬한 경우에\nAI 예측이 맞은 비율",
           "missed_fail_rate": "깨지는 계획을 AI가\n'버틴다'고 잘못 본 비율",
           "accuracy": "AI 예측이 맞은 비율\n(전체)"}
COLORS = {"active": "#c2410c", "random": "#64748b"}
LABELS = {"active": "AI가 고른 순서로 계산", "random": "아무 순서로 계산"}


def learning_curves(curve: list[dict], path: Path) -> None:
    fig, axes = plt.subplots(1, len(METRICS), figsize=(4.2 * len(METRICS), 3.6))
    for ax, (key, title) in zip(axes, METRICS.items()):
        for m in ("active", "random"):
            rs = [r for r in curve if r["method"] == m and r[key] is not None]
            budgets = sorted({r["budget"] for r in rs})
            vals = [[r[key] for r in rs if r["budget"] == b] for b in budgets]
            mean = [np.mean(v) for v in vals]
            ax.plot(budgets, mean, marker="o", color=COLORS[m], label=LABELS[m])
            ax.fill_between(budgets, [min(v) for v in vals], [max(v) for v in vals], color=COLORS[m], alpha=0.15)
        ax.set_title(title)
        ax.set_xlabel("계산기로 계산한 횟수")
        ax.grid(alpha=0.3)
    axes[0].legend()
    fig.suptitle("계산 횟수가 같을 때 AI 예측 모델이 얼마나 정확해지나 (띠 = 3번 반복한 결과의 최저~최고)", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def importance_bar(imp: dict, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(6, 3.6))
    names = list(imp)[::-1]
    ax.barh([NAMES.get(n, n) for n in names], [imp[n] for n in names], color="#c2410c")
    ax.set_xlabel("이 가정을 뒤섞으면 AI 예측 정확도가 떨어지는 정도")
    ax.set_title("어떤 가정이 고객 계획의 성패를 가르나", fontsize=10)
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def _ticks(values: list, name: str) -> tuple[list[int], list[str]]:
    step = max(1, len(values) // 6)
    pos = list(range(0, len(values), step))
    return pos, [value(name, values[i]) for i in pos]


def slice_map(rows: list[dict], floor: float, path: Path) -> None:
    """색 = 계산기가 낸 은퇴 전 최저 현금(빨강 = 0원 아래 = 고객 계획이 깨짐), 점선 = AI 예측 모델이 짐작한 경계."""
    xs = list(dict.fromkeys(r["x"] for r in rows))
    ys = list(dict.fromkeys(r["y"] for r in rows))
    E = np.full((len(ys), len(xs)), np.nan)
    P = np.full_like(E, np.nan)
    for r in rows:
        i, j = ys.index(r["y"]), xs.index(r["x"])
        E[i, j], P[i, j] = r["engine_margin"] / 1e4, r["pred_won"] / 1e4
    lo, hi = np.nanmin(E), np.nanmax(E)
    norm = TwoSlopeNorm(vcenter=floor / 1e4, vmin=min(lo, floor / 1e4 - 1), vmax=max(hi, floor / 1e4 + 1))
    fig, ax = plt.subplots(figsize=(6.4, 5))
    im = ax.imshow(E, origin="lower", aspect="auto", cmap="RdBu", norm=norm)
    if np.nanmin(P) < floor / 1e4 < np.nanmax(P):
        ax.contour(P, levels=[floor / 1e4], colors="black", linestyles="--", linewidths=1.2)
    fig.colorbar(im, ax=ax, label="통장 현금이 가장 적었던 달의 잔액 (만 원, 2027년~은퇴 전)")
    xp, xl = _ticks(xs, rows[0]["x_name"])
    yp, yl = _ticks(ys, rows[0]["y_name"])
    ax.set_xticks(xp, xl, rotation=30)
    ax.set_yticks(yp, yl)
    ax.set_xlabel(NAMES.get(rows[0]["x_name"], rows[0]["x_name"]))
    ax.set_ylabel(NAMES.get(rows[0]["y_name"], rows[0]["y_name"]))
    ax.set_title("나머지 가정은 기본값 · 빨강 = 고객 계획이 깨짐 · 파랑 = 버팀\n점선 = AI 예측 모델이 짐작한 경계", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)
