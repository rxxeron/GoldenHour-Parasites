"""No phone number may reach a log, however it is written. Everything else must stay readable."""

import io
import logging

import pytest

from app.log_privacy import hide_phones, keep_logs_private


@pytest.mark.parametrize(
    "phone",
    [
        "01712345678",
        "01712-345678",
        "01712 345 678",
        "017-1234-5678",
        "0 1 7 1 2 3 4 5 6 7 8",
        "+8801712345678",
        "+880 1712-345678",
        "+880 (0) 1712 345678",
        "8801712345678",
        "008801712345678",
        "+880 2 9551234",
        "০১৭১২৩৪৫৬৭৮",
        "০১৭১২-৩৪৫৬৭৮",
        "+৮৮০ ১৭১২ ৩৪৫৬৭৮",
        "০1৭12-345৬78",
        "01712–345678",
        "\u202a+880\xa01712\u200b345678\u202c",
        "01XXX-220871",
    ],
)
def test_phone_numbers_are_hidden(phone):
    hidden = hide_phones(f"call ashchilo {phone} theke")
    assert "[phone]" in hidden
    assert not any(letter.isdigit() for letter in hidden)


def test_two_numbers_in_one_line_are_both_hidden():
    assert hide_phones("01712345678, 01812345678") == "[phone], [phone]"


@pytest.mark.parametrize(
    "text",
    [
        "2027-01-01 10:15:42,101 WARNING app.engine.worker: Event 17 of R-1 (MESSAGE) failed",
        "TX-7043816 moved 1,250,000 Tk from BC-1029 to DW-0300",
        "১২,৫০,০০০ টাকা, TX-৭০৪৩৮১৬",
        "Freezes until 2027-01-01T23:10:00+06:00, took 0.0171234567890 s",
        "Order 101712345678901",
        'File "app/main.py", line 101, in lifespan',
        "127.0.0.1:50171 - GET /health 200",
    ],
)
def test_other_numbers_stay(text):
    assert hide_phones(text) == text


@pytest.fixture
def written():
    """What two loggers write. The second has a handler of its own, like uvicorn."""
    stream = io.StringIO()
    handlers = {
        logging.getLogger(): logging.StreamHandler(stream),
        logging.getLogger("own"): logging.StreamHandler(stream),
    }
    for logger, handler in handlers.items():
        logger.addHandler(handler)
    logging.getLogger("own").propagate = False
    keep_logs_private()
    yield stream
    for logger, handler in handlers.items():
        logger.removeHandler(handler)


@pytest.mark.parametrize("name", ["app.anything", "own"])
def test_arguments_and_tracebacks_are_covered(written, name):
    try:
        raise ValueError("Failing row contains (Rahima, 01712-345678)")
    except ValueError:
        logging.getLogger(name).exception("Work on %s stopped", "+8801812345678")
    log = written.getvalue()
    assert "Work on [phone] stopped" in log
    assert "Failing row contains (Rahima, [phone])" in log
    assert "345678" not in log


def test_starting_twice_changes_nothing(written):
    keep_logs_private()
    logging.getLogger("own").warning("01712345678")
    assert written.getvalue() == "[phone]\n"
