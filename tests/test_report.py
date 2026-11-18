"""본문 초안 생성 점검: 템플릿 자리표시자가 모두 채워지고, 저장된 초안이 지금 엔진 결과와 같은지."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "report"))

import build_tables as bt                                       # noqa: E402
import pytest                                                    # noqa: E402

# D-041: 제출 본문은 팀 최종안 docx로 바뀌었고, report/본문_초안.md는 D-037 기준 보존본이다.
# 템플릿 채움 점검은 최종안 이전 입력 사본(tests/legacy_v3)으로만 한다.


@pytest.fixture(scope="module", autouse=True)
def _legacy(legacy_inputs):
    yield


def _tables():
    """본문 표와 AI 결과 값(가장 최근 runs/ 폴더)."""
    ai_vals, ai_tables = bt.ai_results()
    tables = {"01_재무상태표.md": bt.t_balance_sheet(), "02_월배분.md": bt.t_monthly_allocation(),
              "03_기본제안_연도별.md": bt.t_base_path(), "04_목표부족액.md": bt.t_goals(),
              "05_시나리오비교.md": bt.t_compare()}
    tables.update({k: b.split("\n\n", 1)[1] for k, b in ai_tables.items()})
    return tables, ai_vals


@pytest.mark.skip(reason="D-041: 본문_초안 템플릿은 D-037 기준 비교안(01·03c) AI 결과를 읽는 보존본. 새 AI 실행은 최종안 A·B·C")
def test_template_fully_filled():
    text = bt.fill((ROOT / "report" / "본문_초안.template.md").read_text(encoding="utf-8"), *_tables())
    assert "{{" not in text


@pytest.mark.skip(reason="D-041: 본문_초안.md는 D-037 기준 보존본 (제출 본문 = 팀 최종안 docx). AI 결과가 새 실행으로 바뀌어 다시 만들지 않음")
def test_saved_draft_is_up_to_date():
    """엔진·가정·템플릿·AI 결과를 바꾸고 `python report/build_tables.py`를 안 돌렸으면 실패한다."""
    saved = (ROOT / "report" / "본문_초안.md").read_text(encoding="utf-8")
    fresh = bt.fill((ROOT / "report" / "본문_초안.template.md").read_text(encoding="utf-8"), *_tables())
    assert saved.split("\n", 2)[2] == fresh


def test_formats():
    assert bt._fmt(1_164_346_741, "eok") == "11억 6,435만"
    assert bt._fmt(4_738_798, "eok") == "474만"
    assert bt._fmt("2029-03", "ym") == "2029년 3월"
    assert bt.signed_shortfall(-13_085_442) == "여유 1,309" and bt.signed_shortfall(288_437) == "부족 29"
