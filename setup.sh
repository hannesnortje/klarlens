#!/usr/bin/env bash
# klarlens one-command installer.
#   git clone <repo> && cd klarlens && ./setup.sh
# Generates the bootstrap secrets (first run only), starts the full stack via
# Docker, waits for it to be healthy, and prints where to log in.
# Idempotent: re-running just (re)starts the stack; an existing .env is never touched.
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '%s\n' "$*"; }

# --- prerequisites -----------------------------------------------------------
if ! command -v docker >/dev/null 2>&1; then
  say "Docker is required but not installed."
  say "  macOS:  brew install orbstack   (or Docker Desktop)"
  say "  Linux:  https://docs.docker.com/engine/install/"
  exit 1
fi
if ! docker compose version >/dev/null 2>&1; then
  say "The 'docker compose' plugin is required (comes with OrbStack / Docker Desktop)."
  exit 1
fi

# --- secret generation (first run only) --------------------------------------
gen_urlsafe() {  # $1 = byte count
  if command -v python3 >/dev/null 2>&1; then
    python3 -c "import secrets; print(secrets.token_urlsafe($1))"
  else
    openssl rand -base64 "$1" | tr '+/' '-_' | tr -d '=\n'; echo
  fi
}

gen_fernet_key() {  # 32 random bytes, urlsafe-base64 WITH padding (Fernet format)
  if command -v python3 >/dev/null 2>&1; then
    python3 - <<'PY'
import base64, os
print(base64.urlsafe_b64encode(os.urandom(32)).decode())
PY
  else
    openssl rand 32 | base64 | tr '+/' '-_'
  fi
}

ADMIN_PASSWORD_NOTE=""
if [ ! -f .env ]; then
  say "Creating .env with generated secrets..."
  cp .env.example .env

  AES_KEY="$(gen_fernet_key)"
  JWT="$(gen_urlsafe 48)"
  ADMIN_PW="$(gen_urlsafe 12)"

  # Portable in-place edit (BSD/macOS sed needs the '' argument)
  sed_i() { if sed --version >/dev/null 2>&1; then sed -i "$@"; else sed -i '' "$@"; fi; }
  sed_i "s|^AES_ENCRYPTION_KEY=.*|AES_ENCRYPTION_KEY=${AES_KEY}|" .env
  sed_i "s|^JWT_SECRET=.*|JWT_SECRET=${JWT}|" .env
  sed_i "s|^ADMIN_PASSWORD=.*|ADMIN_PASSWORD=${ADMIN_PW}|" .env

  ADMIN_PASSWORD_NOTE="${ADMIN_PW}"
else
  say "Existing .env found — keeping it as is."
fi

# --- start the stack ----------------------------------------------------------
say "Building and starting the stack (first build takes a few minutes)..."
docker compose -f docker-compose.yml up -d --build

say "Waiting for the backend to become healthy..."
for _ in $(seq 1 60); do
  if curl -fsS -o /dev/null http://localhost:9080/health 2>/dev/null; then
    HEALTHY=1
    break
  fi
  sleep 3
done
if [ "${HEALTHY:-0}" != "1" ]; then
  say "Backend did not become healthy in time. Check: docker compose logs backend"
  exit 1
fi

# --- done ----------------------------------------------------------------------
ADMIN_EMAIL_VALUE="$(grep '^ADMIN_EMAIL=' .env | cut -d= -f2-)"
say ""
say "============================================================"
say "  klarlens is running."
say ""
say "  Dashboard:  http://localhost:6173"
say "  Login:      ${ADMIN_EMAIL_VALUE:-admin@klarlens.local}"
if [ -n "$ADMIN_PASSWORD_NOTE" ]; then
  say "  Password:   ${ADMIN_PASSWORD_NOTE}   (save this — it is in .env)"
else
  say "  Password:   (ADMIN_PASSWORD from your existing .env)"
fi
say ""
say "  Next steps in the dashboard:"
say "    AI Settings   -> pick a provider and enter API keys (not in .env)"
say "    Data Sources  -> connect a mailbox"
say "============================================================"
