"""Generate a self-contained, offline audit note. No names, document titles from the portal or remote scripts."""

from pathlib import Path
from datetime import datetime, timezone, timedelta
import json


def render(audit, units, dest):
    data = {
        "audit": audit,
        "units": units,
        "created": datetime.now(timezone(timedelta(hours=9))).strftime(
            "%Y.%m.%d %H:%M"
        ),
    }
    markup = (
        Path(__file__).with_name("lh_record_report.html").read_text(encoding="utf-8")
    )
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    target = dest / "업무누락분석.html"
    temp = target.with_suffix(".html.new")
    temp.write_text(markup.replace("/*DATA*/null", raw), encoding="utf-8")
    temp.replace(target)
