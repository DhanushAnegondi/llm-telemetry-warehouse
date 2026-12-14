import re
from pathlib import Path

MASK = "****"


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
        items.append(re.compile(_unquote(item[2:].strip())))
    if not items:
        raise ValueError(f"{config}: blocked_values is empty")
    return items


def scan(text: str, pats: list[re.Pattern[str]]) -> tuple[str, int]:
    hits = 0
    for p in pats:
        text, n = p.subn(MASK, text)
        hits += n
    return text, hits
