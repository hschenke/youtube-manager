"""Helpers to inspect, normalize, and update Music credit blocks in YouTube descriptions."""

import re

MUSIC_HEADER_PREFIX = "🎵 Music:"
MUSIC_HEADER_RE = re.compile(r"(?im)^[ \t]*(?:[🎵🎶][ \t]*)?music[ \t]*:[ \t]*(.*)$")
HEADER_LINE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 &/_-]{1,30}:")
PLACEHOLDER_RE = re.compile(r"^\[.*\]$")


def _is_credit_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if stripped.startswith(("#", "@", "http://", "https://")):
        return False
    return not HEADER_LINE_RE.match(stripped)


def _is_placeholder(text: str) -> bool:
    stripped = text.strip()
    return not stripped or bool(PLACEHOLDER_RE.fullmatch(stripped))


def _find_music_credit(lines: list[str], idx: int, inline: str) -> tuple[str | None, bool]:
    """Return (credit_or_none, consumes_next_line) for a matched MUSIC_HEADER_RE line."""
    if inline:
        return (None if _is_placeholder(inline) else inline), False
    if idx + 1 < len(lines) and _is_credit_line(lines[idx + 1]):
        next_text = lines[idx + 1].strip()
        return (None if _is_placeholder(next_text) else next_text), True
    return None, False


def extract_existing_music(description: str) -> str | None:
    """Return existing music credit under a Music: block, or None if empty/placeholder/absent."""
    lines = description.splitlines()
    for idx, line in enumerate(lines):
        match = MUSIC_HEADER_RE.match(line)
        if not match:
            continue
        credit, _ = _find_music_credit(lines, idx, match.group(1).strip())
        return credit
    return None


def normalize_music_header(description: str) -> tuple[str, bool]:
    """Convert existing Music: header to '🎵 Music: <Artist - Title>' without altering credit."""
    lines = description.splitlines()
    for idx, line in enumerate(lines):
        match = MUSIC_HEADER_RE.match(line)
        if not match:
            continue
        credit, consumes_next = _find_music_credit(lines, idx, match.group(1).strip())
        if credit is None:
            return description, False
        target_line = f"{MUSIC_HEADER_PREFIX} {credit}"
        if not consumes_next and line == target_line:
            return description, False
        updated = list(lines)
        updated[idx] = target_line
        if consumes_next:
            del updated[idx + 1]
        return "\n".join(updated), True
    return description, False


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
    existing, consumes_next = _find_music_credit(lines, idx, inline)
    if existing is not None and not overwrite:
        return "\n".join(lines), False
    updated = list(lines)
    updated[idx] = f"{MUSIC_HEADER_PREFIX} {credit}"
    if consumes_next:
        del updated[idx + 1]
    return "\n".join(updated), True


def inject_music_credit(
    description: str, credit: str, overwrite: bool = False
) -> tuple[str, bool]:
    """Insert or update a '🎵 Music: <credit>' line, returning (text, changed)."""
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
    block = [*leading, f"{MUSIC_HEADER_PREFIX} {clean_credit}"]
    if suffix and suffix[0].strip():
        block.append("")
    new_lines = prefix + block + suffix
    return "\n".join(new_lines).strip("\n"), True
