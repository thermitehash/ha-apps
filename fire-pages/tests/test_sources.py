from __future__ import annotations

from datetime import datetime

import pytest

from fire_pages.sources import SourceError, looks_like_page, page_number, parse_ftr

from .conftest import FOLDER, LINK, STAMP

WRAPPED = f"""PAGE AUDIO! {STAMP} http://
ftrpage.com/{FOLDER}/
FTR000%20PAGE%20AUDIO%2001022026153
045.mp3 #1 ..."""


@pytest.mark.parametrize(
    "text",
    [
        LINK,
        LINK.replace("%20", " "),
        WRAPPED,
        f"PAGE CALL! {STAMP} #1\nEXAMPLE FIRE",
        f"PAGE CALL! {STAMP} #1\n{WRAPPED}",
    ],
)
def test_reads_links_and_notifications(text: str) -> None:
    page = parse_ftr(text, FOLDER)
    assert page.url == LINK
    assert page.paged_at == datetime(2026, 1, 2, 15, 30, 45)
    assert looks_like_page(text)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("hello", "No page recording"),
        (LINK.replace(FOLDER, "ftr111b"), "your department"),
        (LINK.replace("FTR000", "FTR111"), "your department"),
        (LINK.replace("ftrpage.com", "example.com"), "No page recording"),
        (LINK.replace(STAMP, "99999999999999"), "real time"),
        (f"PAGE AUDIO! 01022026153046 {LINK}", "don't match"),
        (f"{LINK} {LINK.replace(STAMP, '01022026153046')}", "more than one"),
        (f"PAGE CALL! {STAMP}\nPAGE CALL! 01022026153046", "more than one"),
    ],
)
def test_refuses(text: str, message: str) -> None:
    with pytest.raises(SourceError, match=message):
        parse_ftr(text, FOLDER)


def test_needs_a_department() -> None:
    with pytest.raises(SourceError, match="Configuration"):
        parse_ftr(LINK, "")


@pytest.mark.parametrize(
    ("text", "number"),
    [
        (LINK, 0),
        (WRAPPED, 1),
        (f"PAGE CALL! {STAMP} #12", 12),
        (f"{LINK} #5\n\nEXAMPLE FIRE\n\nPAGE# 5\n\nSent: 01/02/2026 15:31:20", 5),
        (f"{LINK} #5\nPAGE# 6", 0),  # one of them was misread
        (f"Order #77 is ready\n{LINK}", 0),
        (f"Order #77 is ready\n{LINK} #3", 3),
    ],
)
def test_page_number(text: str, number: int) -> None:
    assert page_number(text) == number
    assert parse_ftr(text, FOLDER).number == number
