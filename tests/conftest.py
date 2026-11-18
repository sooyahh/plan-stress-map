"""테스트 공통 도구.

`legacy_inputs`: 엑셀 v2·v3 대조 테스트가 11-07 최종안 이전의 base·시나리오 사본(tests/legacy_v3/)을 읽게 한다 (D-041).
"""
from pathlib import Path

import pytest

import model.config as config

LEGACY = Path(__file__).resolve().parent / "legacy_v3"
LEGACY_BASE = LEGACY / "base.yaml"
LEGACY_SCENARIOS = LEGACY / "scenarios"


def legacy_scenario_names() -> list[str]:
    return sorted(p.stem for p in LEGACY_SCENARIOS.glob("*.yaml"))


@pytest.fixture(scope="module")
def legacy_inputs():
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(config, "ASSUMPTIONS", LEGACY_BASE)
        mp.setattr(config, "SCENARIOS", LEGACY_SCENARIOS)
        yield
