"""Helpers to inspect and update Music credit blocks in YouTube descriptions."""

import re

MUSIC_HEADER_RE = re.compile(r"(?im)^[ \t]*music[ \t]*:[ \t]*(.*)$")
HEADER_LINE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 &/_-]{1,30}:")


def _is_credit_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if stripped.startswith(("#", "@", "http://", "https://")):
        return False
    return not HEADER_LINE_RE.match(stripped)


def extract_existing_music(description: str) -> str | None:
    """Return existing music credit under a Music: block, or None if empty/absent."""
    lines = description.splitlines()
    for idx, line in enumerate(lines):
        match = MUSIC_HEADER_RE.match(line)
        if not match:
            continue
        inline = match.group(1).strip()
        if inline:
            return inline
        if idx + 1 < len(lines) and _is_credit_line(lines[idx + 1]):
            return lines[idx + 1].strip()
        return None
    return None


def _find_trailing_tag_index(lines: list[str]) -> int:
    idx = len(lines)
    while idx > 0:
        stripped = lines[idx - 1].strip()
        if not stripped or stripped.startswith(("#", "@")):
            idx -= 1
            continue
        break
    return idx


def _replace_at_header(
    lines: list[str], idx: int, inline: str, credit: str, overwrite: bool
) -> tuple[str, bool]:
    has_next = idx + 1 < len(lines) and _is_credit_line(lines[idx + 1])
    if (inline or has_next) and not overwrite:
        return "\n".join(lines), False
    updated = list(lines)
    updated[idx] = "Music:"
    if has_next:
        updated[idx + 1] = credit
    else:
        updated.insert(idx + 1, credit)
    return "\n".join(updated), True


def inject_music_credit(
    description: str, credit: str, overwrite: bool = False
) -> tuple[str, bool]:
    """Insert or update a Music credit in description, returning (text, changed)."""
    clean_credit = credit.strip()
    if not clean_credit:
        return description, False
    lines = description.splitlines()
    for idx, line in enumerate(lines):
        match = MUSIC_HEADER_RE.match(line)
        if match:
            return _replace_at_header(lines, idx, match.group(1).strip(), clean_credit, overwrite)
    insert_at = _find_trailing_tag_index(lines)
    prefix = lines[:insert_at]
    suffix = lines[insert_at:]
    leading = [""] if prefix and prefix[-1].strip() else []
    block = [*leading, "Music:", clean_credit]
    if suffix and suffix[0].strip():
        block.append("")
    new_lines = prefix + block + suffix
    return "\n".join(new_lines).strip("\n"), True
