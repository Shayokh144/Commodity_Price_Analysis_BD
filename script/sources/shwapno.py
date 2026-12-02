"""Shwapno (Bangladesh) product-page scraper.

Each product page includes a schema.org Product with its Offer (price in BDT,
stock status) inside the Next.js payload, as escaped JSON. When a product is
on sale, the payload also has the regular price (oldPriceValue).

robots.txt disallows /api* and query strings, and category lists come from the
API, so we read a fixed list of product pages (rows with provider_name
"Shwapno" in data/URLList.csv) instead of categories.
"""
import json
import re
import time

from common import fetch, fmt_num

_OFFER = re.compile(
    r'"@type":"Product","name":"((?:[^"\\]|\\.)*)".*?"sku":"([^"]*)",'
    r'"offers":\{"@type":"Offer","priceCurrency":"(\w+)","price":([0-9.]+)'
    r'(?:,"priceValidUntil":"[^"]*")?,"availability":"https://schema.org/(\w+)"',
    re.S,
)


def parse_product(html):
    """Return {name, sku, currency, price, regular_price, in_stock} or None."""
    text = html.replace('\\"', '"')
    m = _OFFER.search(text)
    if not m:
        return None
    name, sku, currency, price, availability = m.groups()
    price = float(price)
    # The regular price sits next to the same selling price: "oldPriceValue":30,"price":"৳20","priceValue":20
    old = re.search(r'"oldPriceValue":([0-9.]+),"price":"[^"]*","priceValue":' + re.escape(fmt_num(price)) + r'\b', text)
    # schema.org says InStock even when the page shows "Out of stock"; the page data has the real status.
    out_of_stock = '"stock":"OutOfStock"' in text or '"stockAvailability":"Out of stock"' in text
    try:
        name = json.loads(f'"{name}"')  # decode JSON escapes such as \u0026 (&)
    except ValueError:
        pass
    name = re.sub(r"^Shop\s+|\s+at Shwapno\.com$", "", name.strip())
    return {
        "name": name,
        "sku": sku,
        "currency": currency,
        "price": price,
        "regular_price": float(old.group(1)) if old else None,
        "in_stock": availability == "InStock" and not out_of_stock,
    }


def _weight(weight_raw):
    m = re.match(r"([0-9.]+)\s*([A-Za-z]+)", weight_raw or "")
    return (m.group(1), m.group(2)) if m else ("", "")


def _unit_price(price, value, unit):
    factors = {"kg": ("kg", 1), "g": ("kg", 1000), "gm": ("kg", 1000), "ltr": ("l", 1), "l": ("l", 1), "ml": ("l", 1000)}
    if unit.lower() not in factors or not value or float(value) == 0:
        return "", ""
    base, factor = factors[unit.lower()]
    return fmt_num(price / float(value) * factor), base


def scrape(products, date, time_, delay=5):
    """products: list of dicts with category, url and weight (from URLList.csv).
    Returns ({category: [csv rows]}, [problems], [notes])."""
    rows, problems, notes = {}, [], []
    for p in products:
        url = p["url"]
        try:
            info = parse_product(fetch(url).decode("utf-8", errors="ignore"))
        except Exception as e:
            problems.append(f"Shwapno {url}: {e}")
            info = None
        else:
            if info is None:
                problems.append(f"Shwapno {url}: no price found on the page")
        if info and not info["in_stock"]:
            notes.append(f"Shwapno {url}: out of stock, skipped")
        elif info:
            value, unit = _weight(p["weight"])
            unit_price, unit_price_unit = _unit_price(info["price"], value, unit)
            rows.setdefault(p["category"], []).append([
                info["name"], p["weight"], value, unit,
                f"৳{fmt_num(info['price'])}", fmt_num(info["price"]), "", "",
                date, time_,
                "shwapno", info["currency"], fmt_num(info["regular_price"]), unit_price, unit_price_unit,
                url.rsplit("/", 1)[-1], "", "",
            ])
        time.sleep(delay)  # be polite: one page every few seconds
    return rows, problems, notes
