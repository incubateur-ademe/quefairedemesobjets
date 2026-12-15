import json
import pprint
from datetime import UTC, datetime
from logging import Filter, Formatter, LogRecord


def log_pretty(dictionnary, sort_dicts=False):
    pretty_printer = pprint.PrettyPrinter(indent=2, sort_dicts=sort_dicts)
    """Beautifully log dict with line breaks and indentation in the console

    This can be used in a logger.info(log_pretty(some_dict))

    """
    return f"{pretty_printer.pformat(dictionnary)}\n"


class SkipStaticFilter(Filter):
    """Logging filter to skip logging of staticfiles"""

    def filter(self, record):
        return "GET /static/" not in record.getMessage()


class JsonFormatter(Formatter):
    """One JSON object per log record, on a single line.

    Used in production, where container logs are read in Grafana (Loki):
    a traceback stays in the same entry instead of one entry per line, and
    level and logger can be filtered on as fields.
    """

    def format(self, record: LogRecord) -> str:
        entry = {
            "time": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exc_info"] = self.formatException(record.exc_info)
        if record.stack_info:
            entry["stack_info"] = self.formatStack(record.stack_info)
        return json.dumps(entry, ensure_ascii=False, default=str)
