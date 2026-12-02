#!/usr/bin/env python3
"""Daily Bangladesh scrape, run by GitHub Actions (python-code-runner.yml).

- Shwapno: the product pages listed in data/URLList.csv (provider_name "Shwapno").
- TCB: every daily price file on the first listing page that isn't imported
  yet, so a missed day catches up on the next run.

Writes data/price_data/<source>/<category>/<category>.csv and data/log.txt.
Exits with status 1 if a source had problems (a page with no price, a TCB file
that didn't parse, or no price changing for over 14 days: see staleness.py),
after saving whatever did work. The workflow then still
commits the good data but marks the run as failed, so problems are noticed.

DMart (India) runs from a Mac instead: see script/run_dmart_local.py.
"""
import csv
import sys

from common import PRICE_DATA, REPO_ROOT, append_rows, csv_path, has_date, log, now_bd
from sources import shwapno, tcb
from staleness import frozen_problem

URL_LIST = REPO_ROOT / "data" / "URLList.csv"


def read_url_list():
    with open(URL_LIST, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def run_shwapno(date, time_):
    products = [
        {"category": r["url_name"], "url": r["url_value"], "weight": r.get("weight", "")}
        for r in read_url_list() if r["provider_name"].strip().lower() == "shwapno"
    ]
    # Skip categories already saved today, so a re-run doesn't add duplicates.
    todo = [p for p in products if not has_date(csv_path("shwapno", p["category"]), date)]
    if not todo:
        return [f"Shwapno: already saved for {date}"], []
    rows, problems, notes = shwapno.scrape(todo, date, time_)
    for category, r in rows.items():
        append_rows(csv_path("shwapno", category), r)
    saved = sum(len(r) for r in rows.values())
    msgs = [f"Shwapno: {saved} of {len(todo)} products saved"] + notes
    if saved == 0:
        problems.append("Shwapno: no prices saved at all")
    return msgs, problems


def run_tcb():
    rows, imported, problems, notes = tcb.fetch_new(pages=1, log=lambda m: None)
    for category, r in rows.items():
        append_rows(csv_path("tcb", category), r)
    tcb.mark_imported(imported)
    dates = ", ".join(d for d, _ in imported) or "none (no new file)"
    return [f"TCB: imported {dates}"] + notes, problems


def main():
    date, time_ = now_bd()
    log([f"Bangladesh scrape started ({date} {time_} BD time)"])
    problems = []
    for name, job in (("Shwapno", lambda: run_shwapno(date, time_)), ("TCB", run_tcb)):
        try:
            msgs, probs = job()
        except Exception as e:
            msgs, probs = [], [f"{name}: {e}"]
        log(msgs)
        problems += probs
    # A source whose prices all stopped moving is probably broken (as Chaldal was).
    for source, name in (("shwapno", "Shwapno"), ("tcb", "TCB")):
        frozen = frozen_problem(name, (PRICE_DATA / source).glob("*/*.csv"))
        if frozen:
            problems.append(frozen)
    if problems:
        log(["PROBLEMS:"] + problems)
        return 1
    log(["Bangladesh scrape finished"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
