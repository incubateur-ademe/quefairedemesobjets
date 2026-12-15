import json
import logging
import sys

from core.logging import JsonFormatter


def make_record(msg, *args, exc_info=None):
    return logging.LogRecord(
        name="qfdmo.views",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg=msg,
        args=args,
        exc_info=exc_info,
    )


class TestJsonFormatter:
    def test_fields(self):
        line = JsonFormatter().format(make_record("acteur %s introuvable", "é42"))
        entry = json.loads(line)
        assert entry["level"] == "ERROR"
        assert entry["logger"] == "qfdmo.views"
        assert entry["message"] == "acteur é42 introuvable"
        assert entry["time"].endswith("+00:00")
        assert "exc_info" not in entry

    def test_traceback_stays_on_one_line(self):
        try:
            raise ValueError("boom")
        except ValueError:
            record = make_record("failed", exc_info=sys.exc_info())
        line = JsonFormatter().format(record)
        assert "\n" not in line
        entry = json.loads(line)
        assert "Traceback" in entry["exc_info"]
        assert "ValueError: boom" in entry["exc_info"]
