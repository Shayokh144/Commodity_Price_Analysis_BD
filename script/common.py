"""Shared helpers for the scrapers: fetching, CSV files, dates and logging."""
import csv
import os
import ssl
import time
from datetime import datetime
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
PRICE_DATA = REPO_ROOT / "data" / "price_data"
LOG_FILE = REPO_ROOT / "data" / "log.txt"
BD_TZ = ZoneInfo("Asia/Dhaka")

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

# Same columns for every new source (see docs/data-sources-plan.md in the web app repo).
# The first ten match the Chaldal files, so the web app reads them unchanged.
CSV_HEADER = [
    "product_name", "weight_raw", "weight_value", "weight_unit",
    "price_raw", "price", "discount_price_raw", "discount_price",
    "date", "time",
    "source", "currency", "mrp", "unit_price", "unit_price_unit", "product_id",
    "price_min", "price_max",
]

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def bn_digits(text):
    """Turn Bangla digits into ASCII digits: '২৯-১১-২০২৬' -> '29-11-2026'."""
    return str(text).translate(_BN_DIGITS)


def fetch(url, context=None, timeout=60, retries=2):
    """GET a URL and return its bytes. Retries a couple of times on errors."""
    for attempt in range(retries + 1):
        try:
            with urlopen(Request(url, headers=HEADERS), timeout=timeout, context=context) as resp:
                return resp.read()
        except Exception:
            if attempt == retries:
                raise
            time.sleep(5 * (attempt + 1))


def tcb_ssl_context():
    """tcb.gov.bd sends its certificate without the Sectigo intermediate, so
    Python can't build the chain on its own. Add that intermediate (checked in
    under script/certs) on top of the normal public roots. Verification stays on."""
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        ctx = ssl.create_default_context()
    ctx.load_verify_locations(str(Path(__file__).parent / "certs" / "sectigo-dv-r36.pem"))
    return ctx


def now_bd():
    """Today's date (DD-MM-YYYY) and time in Bangladesh."""
    now = datetime.now(BD_TZ)
    return now.strftime("%d-%m-%Y"), now.strftime("%H:%M:%S")


def csv_path(source, category):
    slug = category.replace(" ", "_")
    return PRICE_DATA / source / slug / f"{slug}.csv"


def has_date(path, date):
    if not path.exists():
        return False
    with open(path, encoding="utf-8") as f:
        return any(row.get("date") == date for row in csv.DictReader(f))


def append_rows(path, rows, header=CSV_HEADER):
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerows(rows)


def fmt_num(x):
    if x is None or x == "":
        return ""
    x = float(x)
    return str(int(x)) if x.is_integer() else f"{x:.2f}"


def log(lines):
    """Print and append to data/log.txt."""
    date, time_ = now_bd()
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        for line in lines:
            print(line, flush=True)
            f.write(f"{date}  {time_}    {line}\n")


def in_github_actions():
    return os.environ.get("GITHUB_ACTIONS") == "true"
