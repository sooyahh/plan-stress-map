"""기획안 v2 5장 수치 검산."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from model.loan import annuity_payment, schedule  # noqa: E402


def test_monthly_payment():
    # 기획안: 월 약 30.4만 원
    assert round(annuity_payment(10_000_000, 0.06, 36)) == 304_219


def test_prepayment_schedule():
    rows = schedule(10_000_000, 0.06, 36, prepay_amount=5_000_000, prepay_after=2)
    # 기획안: 12월 말(2회 상환 후) 잔액 약 949.0만 → 추가상환 후 약 449.0만
    assert round(rows[1]["balance"] + rows[1]["prepayment"]) == 9_490_290
    assert round(rows[1]["balance"]) == 4_490_290
    # 기획안: 재산정 후 월 약 14.4만, 2029년 10월 완납(총 36회)
    assert round(rows[2]["payment"]) == 143_940
    assert len(rows) == 36
    assert rows[-1]["balance"] < 1


def test_full_payoff():
    rows = schedule(10_000_000, 0.06, 36, prepay_amount="all", prepay_after=2)
    assert len(rows) == 2
