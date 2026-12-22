"""Unit tests for description Music block extraction, normalization, and injection."""

from src.description import extract_existing_music, inject_music_credit, normalize_music_header

CHANNEL_TEMPLATE_EMPTY = """All Video Clips - Drone Footage Views 4K + Finest Music:
https://youtube.com/playlist?list=PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ

Map:

Music:

#drone #beach #music #sea #travel

@holgithegreat"""

NEW_TEMPLATE_PLACEHOLDER = """4K Coastal Flight

🎵 Music: [Track Name / Original Instrumental]

#drone #beach"""


def test_extract_existing_music_empty_and_placeholder() -> None:
    assert extract_existing_music(CHANNEL_TEMPLATE_EMPTY) is None
    assert extract_existing_music(NEW_TEMPLATE_PLACEHOLDER) is None
    assert extract_existing_music("Intro\n\nMusic:\n[Track Name]\n\n#drone") is None


def test_extract_existing_music_present_multiline_inline_and_emoji() -> None:
    multiline = "Intro\n\nMusic:\nThe Silicon Scientist - Anna\n\n#drone"
    inline = "Intro\nMusic: Boards of Canada - Roygbiv\n#drone"
    emoji = "Intro\n🎵 Music: Aktasok - Don't forgive (Instrumental)\n#drone"
    assert extract_existing_music(multiline) == "The Silicon Scientist - Anna"
    assert extract_existing_music(inline) == "Boards of Canada - Roygbiv"
    assert extract_existing_music(emoji) == "Aktasok - Don't forgive (Instrumental)"


def test_normalize_music_header() -> None:
    multiline = "Intro\n\nMusic:\nThe Silicon Scientist - Anna\n\n#drone"
    norm_m, changed_m = normalize_music_header(multiline)
    assert changed_m is True
    assert norm_m == "Intro\n\n🎵 Music: The Silicon Scientist - Anna\n\n#drone"

    inline = "Intro\nMusic:   Supergrass - Caught By The Fuzz\n#drone"
    norm_i, changed_i = normalize_music_header(inline)
    assert changed_i is True
    assert norm_i == "Intro\n🎵 Music: Supergrass - Caught By The Fuzz\n#drone"

    already, changed_a = normalize_music_header(norm_m)
    assert changed_a is False
    assert already == norm_m

    placeholder, changed_p = normalize_music_header(NEW_TEMPLATE_PLACEHOLDER)
    assert changed_p is False
    assert placeholder == NEW_TEMPLATE_PLACEHOLDER


def test_inject_music_credit_into_empty_template_and_placeholder() -> None:
    updated, changed = inject_music_credit(
        CHANNEL_TEMPLATE_EMPTY, "The Silicon Scientist - Anna"
    )
    assert changed is True
    assert "🎵 Music: The Silicon Scientist - Anna\n\n#drone" in updated
    assert "Map:\n\n🎵 Music:" in updated
    assert "@holgithegreat" in updated

    filled, filled_changed = inject_music_credit(
        NEW_TEMPLATE_PLACEHOLDER, "Boards of Canada - Roygbiv"
    )
    assert filled_changed is True
    assert "🎵 Music: Boards of Canada - Roygbiv" in filled
    assert "[Track Name / Original Instrumental]" not in filled


def test_inject_music_credit_respects_overwrite_flag() -> None:
    existing = "Intro\n\nMusic:\nOld Artist - Old Track\n\n#drone"
    unchanged, flag_false = inject_music_credit(existing, "New Artist - New Track", overwrite=False)
    assert flag_false is False
    assert unchanged == existing

    updated, flag_true = inject_music_credit(existing, "New Artist - New Track", overwrite=True)
    assert flag_true is True
    assert "🎵 Music: New Artist - New Track" in updated
    assert "Old Artist" not in updated


def test_inject_music_credit_without_header_before_hashtags() -> None:
    desc = "Nice drone flight over Galveston.\n\n#drone #texas\n\n@holgithegreat"
    updated, changed = inject_music_credit(desc, "The Silicon Scientist - Anna")
    assert changed is True
    assert updated == (
        "Nice drone flight over Galveston.\n\n"
        "🎵 Music: The Silicon Scientist - Anna\n\n"
        "#drone #texas\n\n@holgithegreat"
    )
