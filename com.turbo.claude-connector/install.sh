#!/bin/bash
# Creates the private data folder (keys.json lives there, mode 600) and applies the database
# migrations (backend/app.py). Safe to run again.
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
export TRICK_APP_SUPPORT="${TRICK_APP_SUPPORT:-$HOME/app_support/com.turbo.claude-connector}"
mkdir -p "$TRICK_APP_SUPPORT"
chmod 700 "$TRICK_APP_SUPPORT"
python3 "$DIR/backend/app.py" --migrate
chmod 600 "$TRICK_APP_SUPPORT/data.db"
[ ! -f "$TRICK_APP_SUPPORT/keys.json" ] || chmod 600 "$TRICK_APP_SUPPORT/keys.json"
# Left by versions up to 0.3: an Admin API key nothing uses now, and calls logged in usage.db.
(cd "$DIR/backend" && python3 -c "import app; app.forget_admin_key()")
rm -f "$TRICK_APP_SUPPORT/usage.db" "$TRICK_APP_SUPPORT/usage.db.imported"
