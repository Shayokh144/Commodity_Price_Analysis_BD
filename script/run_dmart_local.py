#!/usr/bin/env python3
"""Daily DMart run from a Mac.

DMart blocks GitHub's servers, so this runs on a Mac (scheduled by launchd, see
script/setup_dmart_mac.sh) instead of in GitHub Actions. launchd starts it at
login and then every hour while you are logged in, so the first run of the day
that finds the Mac awake and online collects the data. Each run:

  0. Stops at once if an earlier run already saved today's data (it keeps the
     date in ~/.dmart-scraper/last_success), so the hourly runs cost nothing.
  1. Waits up to a minute for GitHub to be reachable (the Mac may have just
     woken), then resets a dedicated clone (~/.dmart-scraper/repo) to the latest origin/main.
     Your own working copy is never touched.
  2. Skips the run if today's DMart data is already on main.
  3. Scrapes the categories in data/dmart_urls.csv.
  4. Refuses to continue if a category came back empty or DMart showed a store
     other than Andheri, Mumbai.
  5. Appends to data/price_data/dmart/<category>/<category>.csv and
     data/dmart_log.txt, commits on a new branch, pushes, opens a PR and
     squash-merges it with admin rights.

A macOS notification reports failures, so a broken day never passes silently.
It also warns (but still saves) when no DMart price changed for over 14 days,
which usually means the site is serving a frozen page.

Usage:
  run_dmart_local.py              normal daily run
  run_dmart_local.py --dry-run    scrape and write CSVs in --repo-dir, no git
  run_dmart_local.py --force      run even if today's data is already there
"""
import argparse
import csv
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_SLUG = "Shayokh144/Commodity_Price_Analysis_BD"
HOME_DIR = Path.home() / ".dmart-scraper"
DEFAULT_CLONE = HOME_DIR / "repo"
IST = ZoneInfo("Asia/Kolkata")
LAST_SUCCESS = HOME_DIR / "last_success"
NETWORK_WAIT_SECONDS = 60
NETWORK_RETRY_SECONDS = 10
MIN_PRODUCTS_PER_CATEGORY = 5
DATA_DIR = Path("data/price_data/dmart")
LOG_FILE = Path("data/dmart_log.txt")
URL_LIST = Path("data/dmart_urls.csv")


def say(msg):
    print(f"{datetime.now(IST):%Y-%m-%d %H:%M:%S} IST  {msg}", flush=True)


def notify(title, message):
    if sys.platform == "darwin":
        # Pass the text as arguments so quotes in it can't break the AppleScript.
        subprocess.run(
            ["osascript", "-e", "on run argv", "-e", "display notification (item 1 of argv) with title (item 2 of argv)",
             "-e", "end run", message, title],
            check=False,
        )


def run(cmd, cwd, check=True):
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if check and res.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed:\n{res.stdout}{res.stderr}")
    return res.stdout.strip()


def with_network_wait(action, what):
    """Run `action`, retrying for up to NETWORK_WAIT_SECONDS while it fails.

    Right after the Mac wakes, the network is often not up yet; a short wait
    saves the day's run. A failure that outlasts the wait is raised.
    """
    deadline = time.monotonic() + NETWORK_WAIT_SECONDS
    while True:
        try:
            return action()
        except RuntimeError as e:
            if time.monotonic() >= deadline:
                raise
            reason = str(e).strip().splitlines()[-1] if str(e).strip() else "unknown error"
            say(f"{what} failed ({reason}); retrying in {NETWORK_RETRY_SECONDS}s")
            time.sleep(NETWORK_RETRY_SECONDS)


def prepare_clone(repo):
    """Make `repo` an exact copy of origin/main, on a detached HEAD."""
    if not (repo / ".git").exists():
        say(f"Cloning {REPO_SLUG} into {repo}")
        repo.parent.mkdir(parents=True, exist_ok=True)
        with_network_wait(
            lambda: run(["gh", "repo", "clone", REPO_SLUG, str(repo), "--", "--filter=blob:none"], cwd=repo.parent),
            "Cloning",
        )
    with_network_wait(lambda: run(["git", "fetch", "--prune", "origin", "main"], cwd=repo), "Reaching GitHub")
    run(["git", "checkout", "--detach", "--force", "origin/main"], cwd=repo)
    run(["git", "reset", "--hard", "origin/main"], cwd=repo)
    run(["git", "clean", "-fd", "--", "data"], cwd=repo)


def done_today(date):
    return LAST_SUCCESS.exists() and LAST_SUCCESS.read_text().strip() == date


def mark_done(date):
    LAST_SUCCESS.parent.mkdir(parents=True, exist_ok=True)
    LAST_SUCCESS.write_text(date + "\n")


def csv_path(repo, category):
    slug = category.replace(" ", "_")
    return repo / DATA_DIR / slug / f"{slug}.csv"


def has_date(path, date):
    if not path.exists():
        return False
    with open(path, encoding="utf-8") as f:
        return any(row.get("date") == date for row in csv.DictReader(f))


def append_rows(path, header, rows):
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerows(rows)


def merge_pr(repo, pr_url):
    for attempt in range(3):
        res = subprocess.run(
            ["gh", "pr", "merge", pr_url, "--squash", "--admin", "--delete-branch"],
            cwd=repo, capture_output=True, text=True,
        )
        if res.returncode == 0:
            return True
        say(f"Merge attempt {attempt + 1} failed: {res.stderr.strip()}")
        # main may have moved (the Bangladesh job merges daily); bring the branch up to date.
        subprocess.run(["gh", "pr", "update-branch", pr_url], cwd=repo, capture_output=True, text=True)
        time.sleep(15)
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo-dir", type=Path, default=DEFAULT_CLONE, help=f"clone to work in (default {DEFAULT_CLONE})")
    ap.add_argument("--dry-run", action="store_true", help="scrape and write CSVs only; no fetch, commit, push or PR")
    ap.add_argument("--force", action="store_true", help="run even if today's data is already on main")
    ap.add_argument("--chromium-path", default=os.environ.get("CHROMIUM_PATH"), help="use this Chromium instead of Playwright's")
    args = ap.parse_args()
    repo = args.repo_dir.expanduser().resolve()

    # Quiet exit for the hourly runs once the day is done: no network, no log line.
    if not args.dry_run and not args.force and done_today(datetime.now(IST).strftime("%d-%m-%Y")):
        return 0

    if not args.dry_run:
        prepare_clone(repo)

    sys.path.insert(0, str(repo / "script"))
    from sources import dmart  # imported after the reset, so the latest parser is used
    from staleness import frozen_problem

    with open(repo / URL_LIST, encoding="utf-8") as f:
        categories = [(r["category_name"], r["url"]) for r in csv.DictReader(f)]

    now = datetime.now(IST)
    date, time_ = now.strftime("%d-%m-%Y"), now.strftime("%H:%M:%S")

    if not args.force and all(has_date(csv_path(repo, c), date) for c, _ in categories):
        say(f"DMart data for {date} is already on main; nothing to do.")
        if not args.dry_run:
            mark_done(date)
        return 0

    say(f"Scraping {len(categories)} DMart categories")
    results = dmart.scrape_categories(categories, chromium_path=args.chromium_path, log=say)

    problems = []
    for name, r in results.items():
        if r["error"] or len(r["products"]) < MIN_PRODUCTS_PER_CATEGORY:
            problems.append(f"{name}: {r['error'] or str(len(r['products'])) + ' products'}")
        elif not dmart.store_is_expected(r["store"]):
            problems.append(f"{name}: unexpected store '{r['store']}'")
    if problems:
        msg = "; ".join(problems)
        say("Not saving anything. Problems: " + msg)
        notify("DMart scrape failed", msg[:200])
        return 1

    total = 0
    for name, r in results.items():
        rows = [dmart.to_csv_row(p, date, time_) for p in r["products"]]
        append_rows(csv_path(repo, name), dmart.CSV_HEADER, rows)
        total += len(rows)
    with open(repo / LOG_FILE, "a", encoding="utf-8") as f:
        store = next(iter(results.values()))["store"]
        f.write(f"{date}  {time_} IST    {total} products from {len(results)} categories, store '{store}'\n")
    say(f"Saved {total} products")
    frozen = frozen_problem("DMart", (repo / DATA_DIR).glob("*/*.csv"))
    if frozen:
        say("Warning: " + frozen)
        notify("DMart prices look frozen", frozen[:200])

    if args.dry_run:
        say(f"Dry run: CSVs written under {repo / DATA_DIR}; no commit or PR.")
        return 0

    branch = f"dmart-data-{now:%Y%m%d-%H%M}"
    run(["git", "checkout", "-b", branch], cwd=repo)
    run(["git", "add", str(DATA_DIR), str(LOG_FILE)], cwd=repo)
    run(["git", "commit", "-m", f"add DMart data for {date}"], cwd=repo)
    run(["git", "push", "-u", "origin", branch], cwd=repo)
    pr_url = run(
        ["gh", "pr", "create", "--repo", REPO_SLUG, "--base", "main", "--head", branch,
         "--title", f"add DMart data for {date}",
         "--body", f"{total} products from {len(results)} DMart categories (Andheri, Mumbai store), "
                   "collected from a Mac by script/run_dmart_local.py.",
         "--label", "automated-pr"],
        cwd=repo,
    ).splitlines()[-1]
    say(f"Opened {pr_url}")

    if merge_pr(repo, pr_url):
        say("Merged")
        mark_done(date)
        return 0
    notify("DMart PR not merged", f"{pr_url} is open; merge it by hand.")
    mark_done(date)  # today's data is in that PR; don't open another one every hour
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        say(f"Run failed: {e}")
        notify("DMart scrape failed", str(e)[:200])
        sys.exit(1)
