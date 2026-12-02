"""Detect a frozen source: every price identical for more than 14 days.

When Chaldal stopped working, its pages kept loading with the same prices, and
the scraper saved months of repeated data before anyone noticed. Real shelf
prices always move somewhere within two weeks, so a source where no product's
price changed for longer than that is treated as broken.

No imports from common.py, so run_dmart_local.py can use it too.
"""
import csv
from datetime import datetime
from pathlib import Path

MAX_DAYS_UNCHANGED = 14


def _day(date):
    return datetime.strptime(date, "%d-%m-%Y").date()


def last_price_change(csv_files):
    """Return (latest date, date of the most recent price change) across all
    products in the given CSVs, as datetime.date, or (latest, None) if no price
    ever changed. A product is product_id (or name) + pack size; several rows
    for one product on one day are averaged."""
    daily = {}  # product -> {date: [prices]}
    latest = None
    for path in csv_files:
        if not Path(path).exists():
            continue
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                try:
                    day, price = _day(row["date"]), float(row["price"])
                except (KeyError, TypeError, ValueError):
                    continue
                product = ((row.get("product_id") or "").split("?")[0] or row.get("product_name", ""), row.get("weight_raw", ""))
                daily.setdefault(product, {}).setdefault(day, []).append(price)
                latest = day if latest is None or day > latest else latest
    last_change = None
    for days in daily.values():
        prev = None
        for day in sorted(days):
            price = sum(days[day]) / len(days[day])
            if prev is not None and abs(price - prev) > 0.001:
                last_change = day if last_change is None or day > last_change else last_change
            prev = price
    return latest, last_change


def frozen_problem(name, csv_files, max_days=MAX_DAYS_UNCHANGED):
    """A problem message if no price changed for more than max_days, else None.
    Sources with less than max_days of data aren't judged yet."""
    files = list(csv_files)
    latest, last_change = last_price_change(files)
    if latest is None:
        return None
    since = last_change
    if since is None:
        # Never changed: measure from the first day of data.
        firsts = []
        for path in files:
            if Path(path).exists():
                with open(path, encoding="utf-8") as f:
                    firsts += [_day(r["date"]) for r in csv.DictReader(f) if r.get("date")]
        since = min(firsts)
    days = (latest - since).days
    if days > max_days:
        when = f"since {since:%d-%m-%Y}" if last_change else f"in all {days} days of data"
        return f"{name}: no price changed {when} ({days} days); the source may be frozen"
    return None
