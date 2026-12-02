"""DMart (India) category scraper.

DMart renders prices with JavaScript, so this uses headless Chromium (Playwright).
DMart blocks GitHub's servers, so it runs from a Mac instead; see
script/run_dmart_local.py.

With no location chosen, dmart.in serves the Andheri, Mumbai store. Every page
reports which store it showed, so the runner can refuse data from another one.
"""
import re
import time

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
EXPECTED_STORE = ("Andheri", "Mumbai")
MAX_LOAD_MORE = 20  # "View more products" clicks per category

CSV_HEADER = [
    "product_name", "weight_raw", "weight_value", "weight_unit",
    "price_raw", "price", "discount_price_raw", "discount_price",
    "date", "time",
    "source", "currency", "mrp", "unit_price", "unit_price_unit", "product_id",
    "price_min", "price_max",
]

# Each product card has a title link with aria-label "Name : pack size"; climb
# from it to the card that holds the MRP and DMart prices.
_CARDS_JS = """() => {
  const seen = new Set(), out = [];
  for (const a of document.querySelectorAll('a[aria-label][href*="/product/"]')) {
    const href = a.getAttribute('href');
    if (seen.has(href)) continue;
    let el = a;
    for (let i = 0; i < 6 && el.parentElement; i++) {
      el = el.parentElement;
      if (el.innerText.includes('MRP') && el.innerText.includes('DMart')) break;
    }
    seen.add(href);
    out.push({label: a.getAttribute('aria-label'), href, text: el.innerText});
  }
  return out;
}"""

_NUM = r"([0-9][0-9,]*(?:\.[0-9]+)?)"
_UNIT_TO_BASE = {"g": ("kg", 1000), "gm": ("kg", 1000), "kg": ("kg", 1), "ml": ("l", 1000), "l": ("l", 1), "ltr": ("l", 1)}


def _num(s):
    return float(s.replace(",", "")) if s else None


def _fmt(x):
    return "" if x is None else (str(int(x)) if float(x).is_integer() else f"{x:.2f}")


def parse_card(label, href, text):
    """Turn one product card into a dict, or None if it has no DMart price
    (for example an out-of-stock card)."""
    text = re.sub(r"\s+", " ", text)
    price = re.search(r"DMart ₹ ?" + _NUM, text)
    if not price:
        return None
    mrp = re.search(r"MRP ₹ ?" + _NUM, text)
    per_unit = re.search(r"\(₹ ?" + _NUM + r" ?/ ?([0-9.]*) ?([A-Za-z]+)\)", text)

    name, _, weight = label.rpartition(" : ")
    if not name:
        name, weight = label, ""
    w = re.match(r"([0-9.]+)\s*([A-Za-z]+)", weight)

    unit_price, unit_price_unit = None, ""
    if per_unit:
        value, qty, unit = _num(per_unit.group(1)), float(per_unit.group(2) or 1), per_unit.group(3).lower()
        base, factor = _UNIT_TO_BASE.get(unit, (unit, 1))
        unit_price, unit_price_unit = value / qty * factor, base
    elif w and w.group(2).lower() in _UNIT_TO_BASE and float(w.group(1)) > 0:
        # DMart only shows a per-kg price for some packs; work it out from the pack size.
        base, factor = _UNIT_TO_BASE[w.group(2).lower()]
        unit_price, unit_price_unit = _num(price.group(1)) / float(w.group(1)) * factor, base

    return {
        "name": name.strip(),
        "weight_raw": weight.strip(),
        "weight_value": w.group(1) if w else "",
        "weight_unit": w.group(2) if w else "",
        "price_raw": f"₹ {price.group(1)}",
        "price": _num(price.group(1)),
        "mrp": _num(mrp.group(1)) if mrp else None,
        "unit_price": unit_price,
        "unit_price_unit": unit_price_unit,
        "product_id": href,
    }


def to_csv_row(product, date, time_):
    return [
        product["name"], product["weight_raw"], product["weight_value"], product["weight_unit"],
        product["price_raw"], _fmt(product["price"]), "", "",
        date, time_,
        "dmart", "INR", _fmt(product["mrp"]), _fmt(product["unit_price"]), product["unit_price_unit"], product["product_id"],
        "", "",
    ]


def store_from_header(header):
    """The store name from the top of a page, e.g. 'Logo Andheri… Mumbai Earliest Home
    Delivery available Today Search…' -> 'Andheri, Mumbai'. The text after the store
    changes (delivery promise, search box), so cut at the first known word."""
    text = re.sub(r"\s+", " ", header)
    m = re.search(r"Logo\s+(.+?)\s+(?:Earliest|Delivery|Search|Pick ?up|Store)\b", text)
    store = (m.group(1) if m else text[:60]).strip()
    return re.sub(r"\s*…\s*", ", ", store).strip(" ,")


def store_is_expected(store):
    return all(word.lower() in store.lower() for word in EXPECTED_STORE)


def scrape_categories(categories, chromium_path=None, log=print):
    """categories: list of (category_name, url).
    Returns {category_name: {"store": str, "products": [dict], "error": str | None}}."""
    from playwright.sync_api import sync_playwright

    results = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"], executable_path=chromium_path or None)
        context = browser.new_context(user_agent=UA, locale="en-US")
        page = context.new_page()
        for name, url in categories:
            entry = {"store": "", "products": [], "error": None}
            try:
                resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
                if resp and resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")
                try:
                    page.wait_for_selector('a[aria-label][href*="/product/"]', timeout=20000)
                except Exception:
                    raise RuntimeError("no products appeared within 20s")
                # A category shows about 45 products, then a "View more products"
                # button. Keep scrolling and clicking it until the full list is loaded.
                for _ in range(MAX_LOAD_MORE):
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    page.wait_for_timeout(1500)
                    more = page.get_by_role("button", name=re.compile("view more products", re.I))
                    if more.count() == 0 or not more.first.is_visible():
                        break
                    before = page.locator('a[aria-label][href*="/product/"]').count()
                    more.first.click()
                    try:
                        page.wait_for_function(
                            f"document.querySelectorAll('a[aria-label][href*=\"/product/\"]').length > {before}", timeout=15000
                        )
                    except Exception:
                        break
                entry["store"] = store_from_header(page.inner_text("body")[:300])
                cards = page.evaluate(_CARDS_JS)
                entry["products"] = [p_ for p_ in (parse_card(c["label"], c["href"], c["text"]) for c in cards) if p_]
            except Exception as e:
                entry["error"] = str(e)
            log(f"{name}: {len(entry['products'])} products, store '{entry['store']}'" + (f", error: {entry['error']}" if entry["error"] else ""))
            results[name] = entry
            time.sleep(5)  # be polite: one page every few seconds
        browser.close()
    return results
