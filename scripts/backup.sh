#!/usr/bin/env bash
# backup.sh — PostgreSQL database backup to S3
set -euo pipefail

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_FILE="toppergrade_backup_${TIMESTAMP}.sql.gz"
S3_BUCKET="${S3_BUCKET_NAME:-toppergrade-uploads-prod}"
S3_PREFIX="backups/postgres"

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Starting backup: $BACKUP_FILE"

# Dump from running postgres container
docker compose exec -T postgres \
    pg_dump -U "${POSTGRES_USER:-toppergrade}" "${POSTGRES_DB:-toppergrade}" \
  | gzip > "/tmp/$BACKUP_FILE"

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Backup size: $(du -sh /tmp/$BACKUP_FILE | cut -f1)"

# Upload to S3
aws s3 cp "/tmp/$BACKUP_FILE" "s3://$S3_BUCKET/$S3_PREFIX/$BACKUP_FILE" \
    --storage-class STANDARD_IA

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Uploaded to s3://$S3_BUCKET/$S3_PREFIX/$BACKUP_FILE"

# Clean up local file
rm -f "/tmp/$BACKUP_FILE"

# Prune S3 backups older than 30 days
aws s3 ls "s3://$S3_BUCKET/$S3_PREFIX/" \
  | awk '{print $4}' \
  | while read -r key; do
      file_date=$(echo "$key" | grep -oP '\d{8}')
      if [[ -n "$file_date" ]]; then
          cutoff=$(date -d "30 days ago" +%Y%m%d)
          if [[ "$file_date" < "$cutoff" ]]; then
              aws s3 rm "s3://$S3_BUCKET/$S3_PREFIX/$key"
              echo "Deleted old backup: $key"
          fi
      fi
  done

echo "[$(date -u +%Y-%m-%dT%H:%M:%SZ)] Backup complete."
