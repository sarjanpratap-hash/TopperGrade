#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────
#  ssl-init.sh — Obtain Let's Encrypt certificates via Certbot (webroot)
#
#  Usage:
#    chmod +x scripts/ssl-init.sh
#    ./scripts/ssl-init.sh toppergrade.com admin@toppergrade.com
#
#  Prerequisites:
#    • Docker + docker compose running (nginx must be serving port 80)
#    • DNS A records pointing toppergrade.com + api.toppergrade.com to this IP
# ──────────────────────────────────────────────────────────────────────────────
set -euo pipefail

DOMAIN="${1:-toppergrade.com}"
EMAIL="${2:-admin@toppergrade.com}"
SSL_DIR="./nginx/ssl"
WEBROOT="./nginx/webroot"

echo "🔒 TopperGrade SSL Init"
echo "   Domain : $DOMAIN"
echo "   Email  : $EMAIL"
echo "   SSL Dir: $SSL_DIR"
echo ""

# Create directories
mkdir -p "$SSL_DIR" "$WEBROOT/.well-known/acme-challenge"

# Check Certbot is available
if ! command -v certbot &>/dev/null; then
    echo "📦 Installing Certbot..."
    sudo apt-get update -qq
    sudo apt-get install -y certbot
fi

# Ensure nginx is running (serves ACME challenge)
echo "🚀 Starting nginx for ACME challenge..."
docker compose up -d nginx || true
sleep 3

# Obtain certificate
echo "🔑 Requesting certificate from Let's Encrypt..."
sudo certbot certonly \
    --webroot \
    --webroot-path "$WEBROOT" \
    --email "$EMAIL" \
    --agree-tos \
    --no-eff-email \
    --domains "$DOMAIN,www.$DOMAIN,api.$DOMAIN" \
    --cert-name toppergrade

# Copy certs to nginx/ssl/
echo "📋 Copying certs to $SSL_DIR..."
sudo cp /etc/letsencrypt/live/toppergrade/fullchain.pem "$SSL_DIR/fullchain.pem"
sudo cp /etc/letsencrypt/live/toppergrade/privkey.pem   "$SSL_DIR/privkey.pem"
sudo chown "$USER:$USER" "$SSL_DIR/"*.pem

# Reload nginx
echo "🔄 Reloading nginx..."
docker compose exec nginx nginx -s reload

echo ""
echo "✅ SSL certificates installed successfully!"
echo "   Certificate: $SSL_DIR/fullchain.pem"
echo "   Private key: $SSL_DIR/privkey.pem"
echo "   Expires: $(sudo certbot certificates 2>/dev/null | grep 'Expiry Date' | head -1)"
echo ""
echo "📅 Auto-renewal is handled by: scripts/ssl-renew.sh (add to crontab)"
echo "   0 0 1 * * /opt/toppergrade/scripts/ssl-renew.sh >> /var/log/certbot-renew.log 2>&1"
