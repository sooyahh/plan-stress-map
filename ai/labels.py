"""엔진 결과 → 참값 라벨 (결정표 D-A4).

실패 = 은퇴 전(근로 마지막 달까지) 월말 현금이 cash_floor 미만인 달이 있음.
유형 = 처음 실패한 해가 전세 이전 연도면 jeonse, 자가 매입 연도면 home, 그 밖은 other.
원인 = 처음 실패한 달에 가장 크게 나빠진 항목의 생애 사건 (ai/causes.py, D-028).
학습 대상은 margin_from 이후 은퇴 전 최저 현금(margin, 연속값)이다 (DECISIONS D-026).
2026년 10~12월 최저 현금(02는 630만)은 충격이 닿기 전이라 모든 표본에서 같아, 전체 최저 현금만 쓰면
실패하지 않는 표본이 모두 같은 값이 되어 학습 신호가 없다.
"""
from __future__ import annotations

from ai.causes import failure_cause
from model.cashflow import simulate, ym


def label(cfg: dict, cash_floor: float = 0, margin_from: str | None = None, result: dict | None = None) -> dict:
    """result: 같은 cfg로 이미 돌린 simulate(cfg) 결과가 있으면 넘겨 다시 계산하지 않는다 (DECISIONS D-061)."""
    r = simulate(cfg) if result is None else result
    work_end = (cfg["client"]["birth_year"] + cfg["client"]["retirement_age"]) * 12   # 엔진의 work_end_idx
    pre = [m for m in r["monthly"] if ym(m["month"]) <= work_end]
    low = min(pre, key=lambda m: m["cash"])
    window = [m for m in pre if margin_from is None or ym(m["month"]) >= ym(margin_from)]
    margin = min(window, key=lambda m: m["cash"])
    first = next((m["month"] for m in pre if m["cash"] < cash_floor), None)
    L = cfg["life_events"]
    kind = None
    if first:
        year = int(first[:4])
        kind = "jeonse" if year == L["jeonse"]["year"] else "home" if year == L["home_purchase"]["year"] else "other"
    cause = failure_cause(r, cfg, first) if first else {"cause": None, "trigger_won": None, "recent_event": None,
                                                         "net_12m_before": None}
    recent = cause["recent_event"]
    return {"min_cash": low["cash"], "min_cash_month": low["month"], "fail": first is not None,
            "first_fail_month": first, "fail_type": kind, "margin": margin["cash"], "margin_month": margin["month"],
            "fail_cause": cause["cause"], "trigger_won": cause["trigger_won"],
            "recent_event": recent["cause"] if recent else None, "recent_event_month": recent["month"] if recent else None,
            "net_12m_before": cause["net_12m_before"], "checks": len(r["checks"])}
