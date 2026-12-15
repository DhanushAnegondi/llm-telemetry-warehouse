import re
from pathlib import Path

MASK = "****"
RE2_TO_PYTHON = {r"\p{Nd}": r"\d", r"\p{Zs}": " \u00a0\u1680\u2000-\u200a\u202f\u205f\u3000"}


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _unquote(item: str) -> str:
    if item.startswith("'") and item.endswith("'"):
        return item[1:-1].replace("''", "'")
    if item.startswith('"'):
        raise ValueError(f"double-quoted pattern not supported: {item}")
    return item


def patterns(config: Path) -> list[re.Pattern[str]]:
    lines = config.read_text().splitlines()
    stripped = [line.strip() for line in lines]
    at = stripped.index("blocked_values:")
    items = []
    for line, item in zip(lines[at + 1 :], stripped[at + 1 :], strict=True):
        if item.startswith("#"):
            continue
        if _indent(line) <= _indent(lines[at]) or not item.startswith("- "):
            break
        pattern = _unquote(item[2:].strip())
        if r"\p{Zs}" in re.sub(r"\[[^\]]*\]", "", pattern):
            raise ValueError(f"{config}: \\p{{Zs}} is supported only inside [...]: {pattern}")
        for re2, python in RE2_TO_PYTHON.items():
            pattern = pattern.replace(re2, python)
        items.append(re.compile(pattern))
    if not items:
        raise ValueError(f"{config}: blocked_values is empty")
    return items


def scan(text: str, pats: list[re.Pattern[str]]) -> tuple[str, int]:
    hits = 0
    for p in pats:
        text, n = p.subn(MASK, text)
        hits += n
    return text, hits
