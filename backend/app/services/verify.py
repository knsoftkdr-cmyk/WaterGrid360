"""Task 49: independent verification. Plain code (no AI) checks that the numbers in an AI answer are present in
the data the tools returned. A number that is not found may be a sum the model worked out, or a mistake."""

from __future__ import annotations

import re

SKIP = (r"\b[A-Za-z]+[-_]?\d[\w-]*",  # ids: P1, D45, INC-0006
        r"\b\d{4}-\d{2}-\d{2}\b", r"\b\d{1,2}:\d{2}(?::\d{2})?\b",
        r"\b\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w*(?:\s+\d{4})?",
        r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2}(?:,?\s+\d{4})?",
        r"(?m)^\s*\d+[.)]\s")  # list numbering
NUMBER = re.compile(r"(?<![\d.])\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[str]:
    return [m.group().replace(",", "").rstrip(".") for m in NUMBER.finditer(text)]


def check_numbers(answer: str, results: list[str]) -> dict:
    for pattern in SKIP:
        answer = re.sub(pattern, " ", answer)
    data = [float(n) for text in results for n in _numbers(text)]
    checked, missing = 0, []
    for n in _numbers(answer):
        value = float(n)
        if "." not in n and value <= 10:  # small counts the model makes by listing items
            continue
        places = len(n.split(".")[1]) if "." in n else 0
        checked += 1
        if not any(abs(round(x, places) - value) < 1e-9 for x in data) and n not in missing:
            missing.append(n)
    return {"checked": checked, "not_found": missing}
