from __future__ import annotations

import logging

from mpp.logging_setup import RedactionFilter


def _record(message: str) -> logging.LogRecord:
    return logging.LogRecord("test", logging.INFO, __file__, 1, message, (), None)


def test_secrets_are_scrubbed():
    redaction = RedactionFilter(["topsecret"])
    record = _record("value=topsecret token=123456789:AAFFddSOMEfakeTOKEN1234567890abcdef")
    assert redaction.filter(record) is True
    message = record.getMessage()
    assert "topsecret" not in message
    assert "123456789" not in message
    assert "AAFFddSOMEfakeTOKEN" not in message


def test_phone_is_scrubbed():
    redaction = RedactionFilter()
    record = _record("call +989121234567 now")
    redaction.filter(record)
    assert "+989121234567" not in record.getMessage()


def test_args_are_scrubbed():
    redaction = RedactionFilter(["abcdef123456"])
    record = logging.LogRecord(
        "test", logging.INFO, __file__, 1, "secret=%s", ("abcdef123456",), None
    )
    redaction.filter(record)
    assert "abcdef123456" not in record.getMessage()
