"""Unit tests for description Music block extraction and injection."""

from src.description import extract_existing_music, inject_music_credit

CHANNEL_TEMPLATE_EMPTY = """All Video Clips - Drone Footage Views 4K + Finest Music:
https://youtube.com/playlist?list=PLD8tbuzegHUjZOJBlK5LtLlF6GzSYbbnQ

Map:

Music:

#drone #beach #music #sea #travel

@holgithegreat"""


def test_extract_existing_music_empty_template() -> None:
    assert extract_existing_music(CHANNEL_TEMPLATE_EMPTY) is None


def test_extract_existing_music_present_multiline_and_inline() -> None:
    multiline = "Intro\n\nMusic:\nThe Silicon Scientist - Anna\n\n#drone"
    inline = "Intro\nMusic: Boards of Canada - Roygbiv\n#drone"
    assert extract_existing_music(multiline) == "The Silicon Scientist - Anna"
    assert extract_existing_music(inline) == "Boards of Canada - Roygbiv"


def test_inject_music_credit_into_empty_template() -> None:
    updated, changed = inject_music_credit(
        CHANNEL_TEMPLATE_EMPTY, "The Silicon Scientist - Anna"
    )
    assert changed is True
    assert "Music:\nThe Silicon Scientist - Anna\n\n#drone" in updated
    assert "Map:\n\nMusic:" in updated
    assert "@holgithegreat" in updated


def test_inject_music_credit_respects_overwrite_flag() -> None:
    existing = "Intro\n\nMusic:\nOld Artist - Old Track\n\n#drone"
    unchanged, flag_false = inject_music_credit(existing, "New Artist - New Track", overwrite=False)
    assert flag_false is False
    assert unchanged == existing

    updated, flag_true = inject_music_credit(existing, "New Artist - New Track", overwrite=True)
    assert flag_true is True
    assert "Music:\nNew Artist - New Track" in updated
    assert "Old Artist" not in updated


def test_inject_music_credit_without_header_before_hashtags() -> None:
    desc = "Nice drone flight over Galveston.\n\n#drone #texas\n\n@holgithegreat"
    updated, changed = inject_music_credit(desc, "The Silicon Scientist - Anna")
    assert changed is True
    assert updated == (
        "Nice drone flight over Galveston.\n\n"
        "Music:\nThe Silicon Scientist - Anna\n\n"
        "#drone #texas\n\n@holgithegreat"
    )
