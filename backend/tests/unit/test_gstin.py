import pytest

from app.common.gstin import build_gstin, checksum_char, clean_gstin, is_valid_gstin, pan_of


def test_build_produces_valid_gstin() -> None:
    gstin = build_gstin("27", "ZZZCA0001A")
    assert len(gstin) == 15
    assert gstin[:13] == "27ZZZCA0001A1"
    assert gstin[13] == "Z"
    assert is_valid_gstin(gstin)


def test_wrong_check_character_is_invalid() -> None:
    gstin = build_gstin("27", "ZZZCA0001A")
    wrong = gstin[:14] + ("0" if gstin[14] != "0" else "1")
    assert not is_valid_gstin(wrong)


@pytest.mark.parametrize(
    "value",
    ["", "27ZZZCA0001A1Z", "27ZZZCA0001A1Z55", "2XZZZCA0001A1Z5", "27ZZZCA0001A0Z5"],
)
def test_bad_structure_is_invalid(value: str) -> None:
    assert not is_valid_gstin(value)


def test_cleanup_handles_case_and_invisible_spaces() -> None:
    gstin = build_gstin("27", "ZZZCA0001A")
    messy = f" {gstin[:5].lower()} {gstin[5:10]}​{gstin[10:]} "
    assert clean_gstin(messy) == gstin
    assert is_valid_gstin(messy)


def test_pan_extraction() -> None:
    assert pan_of(build_gstin("29", "ZZZCA0003A")) == "ZZZCA0003A"


def test_checksum_needs_14_chars() -> None:
    with pytest.raises(ValueError, match="14"):
        checksum_char("27ZZZ")
