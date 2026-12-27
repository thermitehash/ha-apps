from __future__ import annotations

from datetime import date, datetime

import pytest

from fire_pages.sources import (
    SourceError,
    looks_like_history,
    looks_like_page,
    page_number,
    parse_ftr,
    parse_history,
)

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


HISTORY = """Type
Alert time
January 2
PAGE CALL #3
16:00:00
PAGE AUDIO #2 15:31:20
PAGE CALL #2 15:30:45

PAGE AUDIO #5

00:00:20
December 31
PAGE CALL #5
23:59:50
PAGE AUDIO #4
09:00:40
Response
"""
TODAY = date(2026, 1, 3)


def read(*texts: str, today: date = TODAY) -> tuple[list[str], list[str]]:
    pages, unread = parse_history(texts, FOLDER, today)
    assert all(page.listed for page in pages)
    return [f"{page.number}:{page.stamp}" for page in pages], unread


def test_history_list() -> None:
    assert looks_like_history(HISTORY)
    assert not looks_like_history(WRAPPED)
    pages, unread = read(HISTORY.replace("PAGE AUDIO #5\n\n00:00:20\n", ""))
    assert pages == ["5:12312025235950", "2:01022026153045", "3:01022026160000"]
    assert unread == ["page 4 on Dec 31"]  # its PAGE CALL row isn't in the picture


def test_history_over_midnight() -> None:
    text = "January 2\nPAGE AUDIO #9 00:00:20\nJanuary 1\nPAGE CALL #9 23:59:50"
    assert read(text) == (["9:01012026235950"], [])


@pytest.mark.parametrize(
    "texts",
    [
        ("January 2\nPAGE CALL #2 15:30:45", "January 2\nPAGE CALL #2 15:30:46"),
        ("January 2\nPAGE AUDIO #2 15:31:20\nPAGE CALL #2 13:30:45",),
        ("January 2\nPAGE AUDIO #2\nPAGE CALL #2 15:30:45",),
        ("January 2\nPAGE CALL #2 15:30:4S",),
        ("January 2\nPAGE CALL #2 25:30:45",),
    ],
)
def test_history_doubtful_rows_are_left_out(texts: tuple[str, ...]) -> None:
    assert read(*texts) == ([], ["page 2 on Jan 2"])


def test_history_readings_add_up() -> None:
    one, other = "January 2\nPAGE CALL #2", "January 2\nPAGE CALL #2 15:30:45"
    assert read(one, other) == (["2:01022026153045"], [])


def test_history_dates() -> None:
    assert read("PAGE CALL #2 15:30:45") == ([], ["page 2 (no clear date)"])
    assert read("February 30\nPAGE CALL #2 15:30:45")[0] == []
    assert read("January 4\nPAGE CALL #2 15:30:45")[0] == ["2:01042025153045"]


def test_history_missed_date_heading() -> None:
    dated = """January 2
PAGE CALL #2 15:30:45
PAGE CALL #1 08:10:00
January 1
PAGE CALL #4 18:20:00"""
    missed = dated.replace("January 1", "Januarv l")
    pages = ["4:01012026182000", "1:01022026081000", "2:01022026153045"]
    assert read(dated, missed) == (pages, [])
    assert read(missed, dated.replace("January 2", "")) == (pages, [])
    # Never put on the wrong day, which would be another recording's name.
    assert read(missed) == (pages[1:], ["page 4 (no clear date)"])
    # Two readings that disagree on the day.
    one = "January 2\nPAGE CALL #2 15:30:45"
    pages, unread = read(one, one.replace("y 2", "y 1"))
    assert (pages, unread) == ([], ["page 2 on Jan 2", "page 2 on Jan 1"])
