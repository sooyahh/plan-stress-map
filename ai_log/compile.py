"""entries/*.md를 읽어 요약 표를 출력한다.

사용법:
    python ai_log/compile.py              # 표 출력
    python ai_log/compile.py --todo       # 사람이 아직 안 채운 항목만
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

ENTRIES = Path(__file__).resolve().parent / "entries"


def field(text: str, label: str) -> str:
    m = re.search(rf"^- {label}:\s*(.*)$", text, re.M)
    return m.group(1).strip() if m else ""


def section(text: str, head: str) -> str:
    m = re.search(rf"^## {head}[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--todo", action="store_true")
    a = ap.parse_args()
    rows, pending = [], 0
    for p in sorted(ENTRIES.glob("2*.md")):
        t = p.read_text(encoding="utf-8")
        todo = "TODO(사람 작성)" in t
        pending += todo
        if a.todo and not todo:
            continue
        title = t.splitlines()[0].lstrip("# ").strip()
        rows.append((p.name, field(t, "일시"), field(t, "도구/모델"), field(t, "활용 단계"),
                     title, "미작성" if todo else "완료"))
    print("| 파일 | 일시 | 도구/모델 | 단계 | 주제 | 사람 작성 |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(c.replace("|", "/") for c in r) + " |")
    print(f"\n총 {len(rows)}건 표시, 사람 작성 대기 {pending}건")


if __name__ == "__main__":
    main()
