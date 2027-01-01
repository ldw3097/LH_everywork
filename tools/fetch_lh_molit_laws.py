"""Find current MOLIT instruments missing from the LH citation sample."""

import csv
import re
import time

import requests
from fetch_lh_statutes import BASE, DATE, OUT
from lxml import html


def catalogue():
    rows = []
    for n in range(1, 7):
        path = OUT / f"molit-list-{n}.html"
        if not path.exists():
            u = (
                BASE
                + f"/LSW/lsSc.do?menuId=1&subMenuId=15&tabMenuId=81&cptOfis=1613000&outmax=100&pg={n}"
            )
            r = requests.get(u, timeout=35)
            r.raise_for_status()
            time.sleep(0.4)
            path.write_bytes(r.content)
        h = html.fromstring(path.read_text())
        for i in h.xpath("//tbody/tr"):
            a = i.xpath(".//a/@onclick")[0]
            seq, anc, num, ef = re.findall("'([^']*)'", a)[:4]
            cells = [" ".join(t.text_content().split()) for t in i.xpath("./td")]
            rows.append([cells[1], seq, ef, cells[3]])
    assert (
        len(set(tuple(r[1:3]) for r in rows))
        == len(rows)
        == int(h.xpath('//*[@id="totCnt"]/span')[0].text)
    )
    return rows


if __name__ == "__main__":
    rows = catalogue()
    with (OUT / "molit-list.tsv").open("w") as f:
        csv.writer(f, delimiter="\t").writerows(rows)
    print(len(rows), flush=True)
    with requests.Session() as web:
        for t, seq, ef, _ in rows:
            file = OUT / f"{seq}-{ef}.html"
            if ef > DATE or file.exists():
                continue
            u = (
                BASE
                + f"/LSW/lsInfoR.do?lsiSeq={seq}&efYd={ef}&ancYnChk=0&chrClsCd=010202"
            )
            r = web.get(u, timeout=35)
            r.raise_for_status()
            if b"joNoList" in r.content or (
                seq == "264971" and b"nwYnValue" in r.content
            ):
                file.write_bytes(r.content)
            else:
                print("본문확인", t)
            time.sleep(0.25)
