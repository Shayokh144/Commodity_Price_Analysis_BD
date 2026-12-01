#!/usr/bin/env python3
"""One-off: import TCB's past daily price files (back to May 2021).

Walks the listing pages (10 files each), downloads every file not yet in
data/tcb_imported.csv, and writes them in date order to
data/price_data/tcb/<category>/<category>.csv.

  python3 script/backfill_tcb.py              all pages
  python3 script/backfill_tcb.py --pages 20   only the newest 20 pages (~200 files)

Safe to stop and re-run: files already imported are skipped. The files are
fetched about 1.5 seconds apart, so the full history takes a while.
"""
import argparse
import re
import sys

from common import append_rows, csv_path, fetch, log, tcb_ssl_context
from sources import tcb


def page_count():
    html = fetch(tcb.LISTING, context=tcb_ssl_context()).decode("utf-8", errors="ignore")
    pages = [int(p) for p in re.findall(r'data-page="(\d+)"', html)]
    return max(pages) if pages else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pages", type=int, help="how many listing pages to read (default: all)")
    args = ap.parse_args()
    pages = args.pages or page_count()
    print(f"Reading {pages} listing pages…", flush=True)
    rows, imported, problems, notes = tcb.fetch_new(pages=pages)
    if imported:
        # Rows are appended in date order. If the daily job already added newer
        # rows, the file ends up out of order; the web app sorts by date anyway.
        for category, r in rows.items():
            append_rows(csv_path("tcb", category), r)
        tcb.mark_imported(imported)
    log([f"TCB backfill: imported {len(imported)} files"] + notes + problems)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
