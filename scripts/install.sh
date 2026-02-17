#!/usr/bin/env bash

set -euo pipefail

REPO_URL="https://github.com/vpuhoff/telegram-message-relay.git"
REPO_NAME="telegram-message-relay"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$SCRIPT_DIR/../docker-compose.yml" ]; then
  REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
else
  REPO_DIR=""
fi

require_cmd() {
  local cmd="$1"
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "Error: required command not found: $cmd"
    exit 1
  fi
}

ask() {
  local prompt="$1"
  local default_value="${2:-}"
  local value=""

  if [ -n "$default_value" ]; then
    read -r -p "$prompt [$default_value]: " value
    echo "${value:-$default_value}"
  else
    read -r -p "$prompt: " value
    echo "$value"
  fi
}

generate_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 32
  else
    python3 - <<'PY'
import secrets
print(secrets.token_hex(32))
PY
  fi
}

render_nginx_conf() {
  local server_name="$1"
  local cert_path="$2"
  local key_path="$3"

  sed \
    -e "s|__SERVER_NAME__|$server_name|g" \
    -e "s|__SSL_CERT_PATH__|$cert_path|g" \
    -e "s|__SSL_KEY_PATH__|$key_path|g" \
    "$REPO_DIR/deploy/nginx/conf.d/site.conf.template" > "$REPO_DIR/deploy/nginx/conf.d/site.conf"
}

write_env_file() {
  local host="$1"
  local http_port="$2"
  local https_port="$3"
  local bot_token="$4"
  local secret_key="$5"

  local base_url="https://$host"
  if [ "$https_port" != "443" ]; then
    base_url="$base_url:$https_port"
  fi

  cat > "$REPO_DIR/.env" <<EOF
BOT_TOKEN=$bot_token
SECRET_KEY=$secret_key
BASE_URL=$base_url
PROTOCOL=https
HOST=$host
PORT=$https_port
HTTP_PORT=$http_port
HTTPS_PORT=$https_port
EOF
}

echo "== Telegram Message Relay quick deploy =="

require_cmd git
require_cmd docker
require_cmd sed

if ! docker compose version >/dev/null 2>&1; then
  echo "Error: Docker Compose v2 is required (docker compose ...)."
  exit 1
fi

if [ -z "$REPO_DIR" ]; then
  TARGET_DIR="$(ask "Install directory" "$PWD/$REPO_NAME")"
  if [ -d "$TARGET_DIR/.git" ]; then
    REPO_DIR="$TARGET_DIR"
    echo "Repository already exists in $REPO_DIR"
  else
    echo "Cloning repository from $REPO_URL ..."
    git clone "$REPO_URL" "$TARGET_DIR"
    REPO_DIR="$TARGET_DIR"
  fi
else
  echo "Using current repository directory: $REPO_DIR"
fi

mkdir -p "$REPO_DIR/data" "$REPO_DIR/deploy/certs" "$REPO_DIR/deploy/nginx/conf.d"

HOST="$(ask "Public host (domain or IP)" "localhost")"
HTTP_PORT="$(ask "HTTP port for nginx" "80")"
HTTPS_PORT="$(ask "HTTPS port for nginx" "443")"
BOT_TOKEN="$(ask "Telegram BOT_TOKEN (required)")"
if [ -z "$BOT_TOKEN" ]; then
  echo "Error: BOT_TOKEN is required."
  exit 1
fi

DEFAULT_SECRET="$(generate_secret)"
SECRET_KEY="$(ask "SECRET_KEY (leave default to use generated)" "$DEFAULT_SECRET")"
if [ -z "$SECRET_KEY" ]; then
  echo "Error: SECRET_KEY is required."
  exit 1
fi

echo "Choose TLS mode:"
echo "  1) Existing certificate files"
echo "  2) Let's Encrypt (certbot)"
TLS_MODE="$(ask "Enter mode number" "1")"

SSL_CERT_PATH=""
SSL_KEY_PATH=""
LE_EMAIL=""

if [ "$TLS_MODE" = "1" ]; then
  CERT_SOURCE_PATH="$(ask "Path to fullchain certificate file")"
  KEY_SOURCE_PATH="$(ask "Path to private key file")"

  if [ ! -f "$CERT_SOURCE_PATH" ]; then
    echo "Error: certificate file does not exist: $CERT_SOURCE_PATH"
    exit 1
  fi
  if [ ! -f "$KEY_SOURCE_PATH" ]; then
    echo "Error: key file does not exist: $KEY_SOURCE_PATH"
    exit 1
  fi

  cp "$CERT_SOURCE_PATH" "$REPO_DIR/deploy/certs/fullchain.pem"
  cp "$KEY_SOURCE_PATH" "$REPO_DIR/deploy/certs/privkey.pem"
  chmod 600 "$REPO_DIR/deploy/certs/fullchain.pem" "$REPO_DIR/deploy/certs/privkey.pem"

  SSL_CERT_PATH="/etc/nginx/certs/fullchain.pem"
  SSL_KEY_PATH="/etc/nginx/certs/privkey.pem"
elif [ "$TLS_MODE" = "2" ]; then
  LE_EMAIL="$(ask "Let's Encrypt contact email")"
  if [ -z "$LE_EMAIL" ]; then
    echo "Error: email is required for Let's Encrypt mode."
    exit 1
  fi
  SSL_CERT_PATH="/etc/letsencrypt/live/$HOST/fullchain.pem"
  SSL_KEY_PATH="/etc/letsencrypt/live/$HOST/privkey.pem"
else
  echo "Error: unknown TLS mode: $TLS_MODE"
  exit 1
fi

write_env_file "$HOST" "$HTTP_PORT" "$HTTPS_PORT" "$BOT_TOKEN" "$SECRET_KEY"
chmod 600 "$REPO_DIR/.env"
render_nginx_conf "$HOST" "$SSL_CERT_PATH" "$SSL_KEY_PATH"

cd "$REPO_DIR"

if [ "$TLS_MODE" = "2" ]; then
  echo "Building app image and issuing Let's Encrypt certificate..."
  docker compose build app
  docker compose up -d app
  docker compose --profile letsencrypt run --rm --service-ports certbot certonly \
    --standalone \
    --non-interactive \
    --agree-tos \
    --email "$LE_EMAIL" \
    -d "$HOST"
  docker compose up -d nginx app
else
  docker compose up -d --build
fi

echo
echo "Deployment complete."
if [ "$HTTPS_PORT" = "443" ]; then
  echo "Service URL: https://$HOST"
else
  echo "Service URL: https://$HOST:$HTTPS_PORT"
fi
echo "Check logs: docker compose logs -f"
if [ "$TLS_MODE" = "2" ]; then
  echo "Renew certs: docker compose --profile letsencrypt run --rm certbot renew --webroot -w /var/www/certbot"
fi
