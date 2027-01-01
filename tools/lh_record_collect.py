"""Read only the remaining pages of the public LH list. Resume without refetching."""

from datetime import datetime, date, timedelta, timezone
import json
import gzip
import shutil
from concurrent.futures import ThreadPoolExecutor
import fetch_lh_record_search as engine

ROOT = engine.BASE
POOL = ROOT.parent / "bulk"
STATE = POOL / "progress.json"
STOP = POOL / "STOP"


# Keep the earlier stratified sample unchanged. Older months cannot displace it.
def source(row, page):
    period = f"{row['first']}_{row['last']}"
    name = f"{page:03}.json.gz"
    path = ROOT / "general" / period / name
    if path.exists():
        return path
    return POOL / "general" / period / name


def part(row, page):
    path = source(row, page)
    if STOP.exists():
        raise RuntimeError("STOP")
    if path.exists():
        d = json.loads(gzip.decompress(path.read_bytes()))["resultData"]
    else:
        d = engine.fetch(
            date.fromisoformat(row["first"]),
            date.fromisoformat(row["last"]),
            False,
            page,
        )
    if int(d["info"]["totalcount"]) != row["n"]:
        raise ValueError("search total changed")
    if len(d["data"]) != min(50, row["n"] - 50 * (page - 1)):
        raise ValueError("page length")
    return [v["IDX_KEY"] for v in d["data"]]


def commit(s):
    s["last_update"] = datetime.now(timezone(timedelta(hours=9))).isoformat(
        timespec="seconds"
    )
    temp = STATE.with_suffix(".new")
    temp.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf8")
    temp.replace(STATE)


def run():
    POOL.mkdir(exist_ok=True)
    engine.BASE = POOL
    intervals = json.loads((ROOT / "windows.json").read_text(encoding="utf8"))
    status = {
        "state": "수집 중",
        "total": sum(v["n"] for v in intervals),
        "periods": {},
    }
    # Include cached pages from each period in the progress count.
    for w in intervals:
        pages = {1, *w["sample"]}
        status["periods"][w["first"]] = {
            "total": w["n"],
            "rows": sum(
                min(50, w["n"] - 50 * (p - 1)) for p in pages if p <= w["pages"]
            ),
            "checked": False,
        }
    source_root = ROOT.parents[2]
    size = sum(x.stat().st_size for x in source_root.rglob("*") if x.is_file())

    def save():
        status["stored_rows"] = sum(v["rows"] for v in status["periods"].values())
        commit(status)

    save()
    try:
        with ThreadPoolExecutor(2) as pool:
            for w in reversed(intervals):
                q = status["periods"][w["first"]]
                seen = set()
                for start in range(1, w["pages"] + 1, 10):
                    if (
                        size > 9_900_000_000
                        or shutil.disk_usage(POOL).free < 2_000_000_000
                    ):
                        raise RuntimeError("storage cap")
                    nums = range(start, min(start + 10, w["pages"] + 1))
                    for p, keys in zip(nums, pool.map(lambda i: part(w, i), nums)):
                        if p not in {1, *w["sample"]}:
                            size += source(w, p).stat().st_size
                            q["rows"] += len(keys)
                        seen.update(keys)
                    save()
                q.update(distinct=len(seen), checked=True)
                save()
                print(w["first"], q, flush=True)
        status["state"] = (
            "수집 완료"
            if all(v["rows"] == v.get("distinct") for v in status["periods"].values())
            else "중복 확인 필요"
        )
        save()
    except Exception as ex:
        status["state"] = "중단"
        status["error"] = str(ex)[:120]
        save()
        raise


if __name__ == "__main__":
    run()
