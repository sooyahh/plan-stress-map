"""계약 예시 생성: app/contracts/examples/*.json 을 실제 엔진 계산으로 만든다 (손으로 쓴 숫자 없음).

    python -m app.engine_api.make_examples

예시 파일 = {"description", "request", "http_status", "response"}. catalog.json은 카탈로그 그대로.
엔진·가정값·stress_space가 바뀌면 다시 실행한다. meta의 시각·커밋은 실행할 때마다 바뀐다.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.engine_api.service import CONTRACT_VERSION, DEFAULT_SCENARIO, catalog, handle

OUT = Path(__file__).resolve().parents[1] / "contracts" / "examples"


def _req(scenario: str, inputs: dict) -> dict:
    return {"contract_version": CONTRACT_VERSION, "scenario": scenario, "inputs": inputs}


def cases(cat: dict) -> list[tuple[str, str, dict]]:
    """(파일 이름, 설명, 요청)."""
    d02 = next(s for s in cat["scenarios"] if s["code"] == DEFAULT_SCENARIO)["defaults"]
    gap = {**d02, "gap_start": "2027-06", "gap_months": 9, "reemployment_ratio": 0.9, "gap_extra_spending": 300_000}
    return [
        ("ok_02_default", "02 권고안 B(최종안), 기본값 그대로 (충격 없음) → 계획 유지", _req(DEFAULT_SCENARIO, d02)),
        ("ok_02_gap_shortfall", "02 권고안 B + 2027-06부터 9개월 휴직, 복귀 소득 90%, 공백 중 월 30만 추가지출 → 전세 이전 달 현금 부족 (D-041 최종안 기준, 이전 예는 2028-06 6개월)",
         _req(DEFAULT_SCENARIO, gap)),
        ("error_out_of_range", "물가 5% (범위 1~4% 밖)", _req(DEFAULT_SCENARIO, {**d02, "inflation": 0.05})),
        ("error_invalid_month", "공백 시작월 형식 오류", _req(DEFAULT_SCENARIO, {**gap, "gap_start": "2028-13"})),
        ("error_gap_start_missing", "공백 기간이 있는데 시작월 null", _req(DEFAULT_SCENARIO, {**gap, "gap_start": None})),
        ("error_unknown_key", "허용 목록 밖 입력(엔진 경로)",
         _req(DEFAULT_SCENARIO, {**d02, "economy.client_income_growth": 0.05})),
        ("error_unknown_scenario", "계약에 없는 시나리오", _req("05b_quit_reemploy", d02)),
    ]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cat = catalog()
    (OUT / "catalog.json").write_text(json.dumps(cat, ensure_ascii=False, indent=2), encoding="utf-8")
    for name, desc, req in cases(cat):
        status, body = handle(req)
        doc = {"description": desc, "request": req, "http_status": status, "response": body}
        (OUT / f"{name}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{name}: HTTP {status} {body.get('verdict', {}).get('label') or body.get('error', {}).get('code')}")


if __name__ == "__main__":
    main()
