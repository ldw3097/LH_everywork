"""Retrieve the unmodified XLSX files linked by LH's annual information-list form."""

from datetime import datetime, timedelta, timezone
import json
import hashlib
import zipfile
from pathlib import Path
from urllib.parse import urlencode, unquote
from urllib.request import urlopen, Request
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

FOLDER = (
    Path(__file__).resolve().parents[1]
    / "sources/lh-public/open-records-20261226/general"
)
PAGE = "https://www.lh.or.kr/user/openInfo/list.do?mid=a10104000000"
URL = "https://www.lh.or.kr/user/openInfo/openInfofileDown"


def now():
    return datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")


def download(year):
    f = FOLDER / f"general_{year}.xlsx"
    meta = f.with_suffix(".json")
    if f.exists() and meta.exists():
        return json.loads(meta.read_text(encoding="utf-8"))
    fields = {"data01": str(year), "data02": "1", "data04": "전체"}
    req = Request(
        URL,
        data=urlencode(fields).encode(),
        headers={
            "Referer": PAGE,
            "User-Agent": "Mozilla/5.0",
            "Accept-Encoding": "identity",
        },
    )
    h = hashlib.sha256()
    with TemporaryDirectory(dir=FOLDER) as tmp:
        dest = Path(tmp) / "file.xlsx"
        with urlopen(req, timeout=25) as reply, dest.open("wb") as out:
            name = unquote(reply.headers.get_filename() or "")
            info = {
                "form": PAGE,
                "endpoint": URL,
                "method": "POST",
                "parameters": fields,
                "filename": name,
                "received": now(),
            }
            print(year, name, reply.headers.get("Content-length"), flush=True)
            while part := reply.read(524288):
                out.write(part)
                h.update(part)
                if out.tell() > 650000000:
                    raise ValueError("size exceeds limit")
            if int(reply.headers.get("Content-length", out.tell())) != out.tell():
                raise ValueError("incomplete")
        with zipfile.ZipFile(dest) as z:
            if z.testzip():
                raise ValueError("CRC")
            sheets = [
                x.get("name")
                for x in ET.fromstring(z.read("xl/workbook.xml")).findall(".//{*}sheet")
            ]
            if not sheets:
                raise ValueError("No sheets")
        info.update(sheets=sheets, size=dest.stat().st_size, sha256=h.hexdigest())
        dest.replace(f)
        meta.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf8")
        return info


if __name__ == "__main__":
    FOLDER.mkdir(parents=True, exist_ok=True)
    for yr in (2025, 2026, 2024):
        try:
            print(download(yr), flush=True)
        except Exception as error:
            print(yr, str(error)[:140], flush=True)
