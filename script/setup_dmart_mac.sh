#!/bin/bash
# One-time setup for the daily DMart scrape on a Mac.
#
#   bash script/setup_dmart_mac.sh            install (runs at login, then every hour)
#   DMART_EVERY_MINUTES=30 bash script/setup_dmart_mac.sh   check more or less often
#   bash script/setup_dmart_mac.sh --uninstall     remove the schedule (keeps ~/.dmart-scraper)
#
# It creates ~/.dmart-scraper with its own clone of the repo and a Python
# virtualenv, and a launchd job that runs script/run_dmart_local.py at login
# and then every hour while you are logged in (and on wake, if a run was due
# while the Mac slept). The first run of the day that gets online collects the
# data; every later run that day stops at once without using the network.
# Needs: git, python3 (3.9+), and the GitHub CLI signed in (`gh auth login`).
set -euo pipefail

REPO_SLUG="Shayokh144/Commodity_Price_Analysis_BD"
HOME_DIR="$HOME/.dmart-scraper"
REPO_DIR="$HOME_DIR/repo"
VENV="$HOME_DIR/venv"
LABEL="com.commoditypricetracker.dmart"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
EVERY_MINUTES="${DMART_EVERY_MINUTES:-60}"

if [[ "${1:-}" == "--uninstall" ]]; then
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Removed the daily DMart job. Delete $HOME_DIR to remove the clone and logs too."
  exit 0
fi

command -v gh >/dev/null || { echo "Install the GitHub CLI first: brew install gh"; exit 1; }
gh auth status >/dev/null 2>&1 || { echo "Sign in first: gh auth login"; exit 1; }
python3 -c 'import sys; assert sys.version_info >= (3, 9)' || { echo "Needs Python 3.9 or newer"; exit 1; }

mkdir -p "$HOME_DIR"

if [[ ! -d "$REPO_DIR/.git" ]]; then
  echo "Cloning $REPO_SLUG into $REPO_DIR"
  gh repo clone "$REPO_SLUG" "$REPO_DIR" -- --filter=blob:none
fi
# Let git push through the gh sign-in, for this clone only.
git -C "$REPO_DIR" config credential.https://github.com.helper ''
git -C "$REPO_DIR" config --add credential.https://github.com.helper '!gh auth git-credential'
git -C "$REPO_DIR" fetch -q origin main
git -C "$REPO_DIR" checkout -q --detach --force origin/main

if [[ ! -x "$VENV/bin/python" ]]; then
  echo "Creating the Python environment"
  python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install -q --upgrade pip playwright
"$VENV/bin/python" -m playwright install chromium

# launchd starts jobs with a minimal PATH; include Homebrew so git and gh are found.
TOOL_PATH="$(dirname "$(command -v gh)"):$(dirname "$(command -v git)"):/usr/bin:/bin:/usr/sbin:/sbin"

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$VENV/bin/python</string>
    <string>$REPO_DIR/script/run_dmart_local.py</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>$((EVERY_MINUTES * 60))</integer>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>$TOOL_PATH</string></dict>
  <key>StandardOutPath</key><string>$HOME_DIR/run.log</string>
  <key>StandardErrorPath</key><string>$HOME_DIR/run.log</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"

cat <<EOF

Done. DMart will be scraped once a day: at login, or the first time in the day
an hourly check (every $EVERY_MINUTES minutes) finds the Mac awake and online.
  Run it now:     launchctl kickstart gui/$(id -u)/$LABEL
  Test, no git:   $VENV/bin/python $REPO_DIR/script/run_dmart_local.py --dry-run
  Watch the log:  tail -f $HOME_DIR/run.log
  Remove:         bash $REPO_DIR/script/setup_dmart_mac.sh --uninstall
EOF
