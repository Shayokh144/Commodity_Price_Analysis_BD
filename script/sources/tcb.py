"""TCB (Trading Corporation of Bangladesh) daily Dhaka retail prices.

TCB publishes one Excel file per working day at https://tcb.gov.bd/pages/daily-rmps
(10 files per listing page, ?page=N, back to May 2021). Each file has today's
min-max retail price for about 55 items, in Bangla.

Item names change spelling over the years (মশুর / মশূর, "নতুন/পুরাতন" added or
dropped), so items are matched on key words (RULES below), not exact names.
Anything that doesn't match is reported, so new items are noticed.

Which files are already imported is recorded in data/tcb_imported.csv.
"""
import csv
import io
import re
import time
import unicodedata
from datetime import datetime

from common import REPO_ROOT, bn_digits, fetch, fmt_num, tcb_ssl_context

LISTING = "https://tcb.gov.bd/pages/daily-rmps"
IMPORTED = REPO_ROOT / "data" / "tcb_imported.csv"
MIN_ITEMS = 30  # a normal file has about 55; fewer means the layout changed

# (category, English name, words that must all appear in the normalised Bangla name).
# First match wins, so more specific rules come first.
RULES = [
    ("rice", "Rice aromatic (Polao)", ["চালসুগন্ধী"]),
    ("rice", "Rice fine (Nazirshail/Miniket)", ["চালসরু"]),
    ("rice", "Rice medium (Paijam)", ["চাল(মাঝারী)"]),
    ("rice", "Rice coarse (Swarna/China IRRI)", ["চাল(মোটা)"]),
    ("flour", "Atta loose", ["আটা", "খোলা"]),
    ("flour", "Atta packet", ["আটা", "প্যাকেট"]),
    ("flour", "Maida loose", ["ময়দা", "খোলা"]),
    ("flour", "Maida packet", ["ময়দা", "প্যাকেট"]),
    ("oil", "Soybean oil loose", ["সয়াবিন", "লুজ"]),
    ("oil", "Soybean oil bottle", ["সয়াবিন", "বোতল"]),
    ("oil", "Super palm oil loose", ["পাম", "সুপার"]),
    ("oil", "Palm oil loose", ["পাম"]),
    ("oil", "Rice bran oil bottle", ["রাইসব্রান"]),
    ("lentil", "Masoor dal coarse", ["মশুর", "বড়"]),
    ("lentil", "Masoor dal medium", ["মশুর", "মাঝারী"]),
    ("lentil", "Masoor dal fine", ["মশুর", "ছোট"]),
    ("lentil", "Mung dal", ["মুগ"]),
    ("lentil", "Anchor dal", ["এ্যাংকর"]),
    ("lentil", "Chickpea", ["ছোলা"]),
    ("vegetable", "Potato", ["আলু"]),
    ("vegetable", "Onion imported", ["পিঁয়াজ", "আমদানি"]),
    ("vegetable", "Onion local", ["পিঁয়াজ"]),
    ("vegetable", "Green chilli", ["কাঁচামরিচ"]),
    ("vegetable", "Brinjal", ["বেগুন"]),
    ("vegetable", "Cucumber", ["শসা"]),
    ("vegetable", "Lemon", ["লেবু"]),
    ("spices", "Garlic imported", ["রসুন", "আমদানি"]),
    ("spices", "Garlic local", ["রসুন"]),
    ("spices", "Ginger imported", ["আদা", "আমদানি"]),
    ("spices", "Ginger local", ["আদা"]),
    ("spices", "Dry chilli imported", ["শুকনামরিচ", "আমদানি"]),
    ("spices", "Dry chilli local", ["শুকনামরিচ"]),
    ("spices", "Turmeric imported", ["হলুদ", "আমদানি"]),
    ("spices", "Turmeric local", ["হলুদ"]),
    ("spices", "Cumin", ["জিরা"]),
    ("spices", "Cinnamon", ["দারুচিনি"]),
    ("spices", "Clove", ["লবঙ্গ"]),
    ("spices", "Cardamom", ["এলাচ"]),
    ("spices", "Coriander seed", ["ধনে"]),
    ("spices", "Bay leaf", ["তেজপাতা"]),
    ("fish", "Rui", ["রুই"]),
    ("fish", "Hilsa", ["ইলিশ"]),
    ("meat", "Beef", ["গরু"]),
    ("meat", "Mutton", ["খাসী"]),
    ("chicken", "Chicken broiler", ["মুরগী", "ব্রয়লার"]),
    ("chicken", "Chicken local", ["মুরগী", "দেশী"]),
    ("powder milk", "Dano milk powder", ["ডানো"]),
    ("powder milk", "Diploma milk powder", ["ডিপ্লোমা"]),
    ("powder milk", "Fresh milk powder", ["ফ্রেশ"]),
    ("powder milk", "Marks milk powder", ["মার্কস"]),
    ("sugar", "Sugar", ["চিনি"]),
    ("salt", "Salt (iodised, packet)", ["লবণ"]),
    ("egg", "Egg (farm)", ["ডিম"]),
    ("fruits", "Dates (regular)", ["খেজুর"]),
]
# Not food prices (writing paper, MS steel rod); skipped without a warning.
# Careful: a bare "রড" would also match "মশুরডাল" once spaces are removed.
IGNORED = ["কাগজ", "এম,এস", "পণ্যেরনাম"]


def _norm(name):
    s = re.sub(r"[\s:ঃ\-–]+", "", str(name))
    # য়, ড়, ঢ় can be one code point or two; NFC always gives the two-code-point
    # form for these letters. Then treat মশূর and মশুর as the same.
    return unicodedata.normalize("NFC", s).replace("\u09c2", "\u09c1")


def match(name):
    n = _norm(name)
    for category, english, words in RULES:
        if all(_norm(w) in n for w in words):
            return category, english
    return None


def parse_unit(unit):
    """'প্রতি কেজি' -> ('1 kg', '1', 'kg'); '৫ লিটার' -> ('5 ltr', '5', 'ltr'); 'প্রতি হালি' -> ('4 pcs', '4', 'pcs')."""
    u = bn_digits(unit or "").strip()
    qty = re.search(r"([0-9.]+)", u)
    qty = qty.group(1) if qty else "1"
    pack = " pack" if "প্যা" in u else ""
    if "কেজি" in u:
        return f"{qty} kg{pack}", qty, "kg"
    if "লিটার" in u:
        return f"{qty} ltr{pack}", qty, "ltr"
    if "গ্রাম" in u:
        return f"{qty} gm{pack}", qty, "gm"
    if "হালি" in u:
        return "4 pcs", "4", "pcs"
    return None


def _num(v):
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(bn_digits(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def parse_file(data, date):
    """data: xlsx bytes. date: DD-MM-YYYY. Returns ({category: [csv rows]}, [unmatched names])."""
    import openpyxl
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # openpyxl warns about drawings it can't read
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    # Usually the only sheet. Some early-2025 files put old reports in front of
    # it, so prefer the sheet by name.
    ws = wb["Daily retail price"] if "Daily retail price" in wb.sheetnames else wb.worksheets[0]
    rows, unmatched, seen = {}, [], set()
    for r in ws.iter_rows(values_only=True):
        if not r or r[0] is None:
            continue
        name = str(r[0]).strip()
        # The price table ends where the list of markets starts; below it, a
        # second table repeats the items whose price changed.
        if "যে সকল" in name:
            break
        if len(r) < 4:
            continue
        low, high = _num(r[2]), _num(r[3])
        if not low and not high:
            continue  # heading row, or TCB had no price that day (0 / #DIV/0!)
        if any(w in _norm(name) for w in IGNORED):
            continue
        m = match(name)
        unit = parse_unit(r[1])
        if not m or not unit:
            unmatched.append(f"{name} | {r[1]}")
            continue
        category, english = m
        weight_raw, value, wunit = unit
        key = (english, weight_raw)
        if key in seen:
            continue
        seen.add(key)
        low, high = low or high, high or low
        mid = (low + high) / 2
        unit_price, unit_price_unit = "", ""
        if wunit in ("kg", "ltr", "gm"):
            factor = 1000 if wunit == "gm" else 1
            unit_price, unit_price_unit = fmt_num(mid / float(value) * factor), ("l" if wunit == "ltr" else "kg")
        rows.setdefault(category, []).append([
            english, weight_raw, value, wunit,
            f"৳{fmt_num(low)}-{fmt_num(high)}", fmt_num(mid), "", "",
            date, "",
            "tcb", "BDT", "", unit_price, unit_price_unit, name,
            fmt_num(low), fmt_num(high),
        ])
    return rows, unmatched


def list_files(page=1):
    """Return [(DD-MM-YYYY, xlsx url)] from one listing page, newest first."""
    url = LISTING if page == 1 else f"{LISTING}?page={page}"
    html = re.sub(r"\s+", " ", fetch(url, context=tcb_ssl_context()).decode("utf-8", errors="ignore"))
    out = []
    for files, date in re.findall(r'data-column="files">(.*?)</td>.*?data-column="publish_date"> <span>([^<]+)</span>', html):
        link = re.search(r'href="([^"]+\.xlsx)"', files, re.I)
        if link:
            out.append((bn_digits(date).strip(), link.group(1)))
    return out


def imported_dates():
    if not IMPORTED.exists():
        return set()
    with open(IMPORTED, encoding="utf-8") as f:
        return {row["date"] for row in csv.DictReader(f)}


def mark_imported(entries):
    new = not IMPORTED.exists()
    with open(IMPORTED, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["date", "url"])
        w.writerows(entries)


def fetch_new(pages=1, delay=1.5, log=print):
    """Download and parse every file on the first `pages` listing pages that
    isn't imported yet. Returns ({category: rows}, [(date, url)], [problems], [notes]),
    with rows in date order."""
    done = imported_dates()
    todo = []
    for page in range(1, pages + 1):
        entries = list_files(page)
        if not entries and page == 1:
            return {}, [], ["TCB: the listing page had no files"], []
        todo += [(d, u) for d, u in entries if d not in done]
        time.sleep(delay)
    # Oldest first, so the CSVs stay in date order.
    todo.sort(key=lambda e: datetime.strptime(e[0], "%d-%m-%Y"))
    rows, imported, problems, notes = {}, [], [], []
    for date, url in todo:
        try:
            file_rows, unmatched = parse_file(fetch(url), date)
        except Exception as e:
            problems.append(f"TCB {date}: {e}")
            continue
        count = sum(len(v) for v in file_rows.values())
        if count < MIN_ITEMS:
            problems.append(f"TCB {date}: only {count} items matched; the file layout may have changed")
            continue
        for cat, r in file_rows.items():
            rows.setdefault(cat, []).extend(r)
        imported.append((date, url))
        if unmatched:
            notes.append(f"TCB {date}: unmatched items: " + "; ".join(unmatched))
        log(f"TCB {date}: {count} items")
        time.sleep(delay)
    return rows, imported, problems, notes
