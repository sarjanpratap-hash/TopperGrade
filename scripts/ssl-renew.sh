#!/usr/bin/env bash
# ssl-renew.sh — Monthly Let's Encrypt certificate renewal
set -euo pipefail

SSL_DIR="./nginx/ssl"

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Renewing SSL certificates..."
sudo certbot renew --quiet --no-self-upgrade

# If renewed, copy new certs and reload nginx
if sudo test -f /etc/letsencrypt/live/toppergrade/fullchain.pem; then
    sudo cp /etc/letsencrypt/live/toppergrade/fullchain.pem "$SSL_DIR/fullchain.pem"
    sudo cp /etc/letsencrypt/live/toppergrade/privkey.pem   "$SSL_DIR/privkey.pem"
    sudo chown "$USER:$USER" "$SSL_DIR/"*.pem
    docker compose exec nginx nginx -s reload
    echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Certificates renewed and nginx reloaded."
else
    echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] No renewal needed."
fi
