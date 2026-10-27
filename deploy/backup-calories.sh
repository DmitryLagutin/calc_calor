#!/bin/bash
# Резервная копия базы дневника калорий.
# sqlite3 .backup корректно копирует базу в режиме WAL, в отличие от cp.
set -e

SOURCE=/opt/calories/data/calories.db
TARGET_DIR=/root/backups/calories
KEEP_DAYS=30

mkdir -p "$TARGET_DIR"
STAMP=$(date +%Y%m%d-%H%M)
docker exec calories python -c "
import sqlite3
source = sqlite3.connect('/app/data/calories.db')
target = sqlite3.connect('/app/data/backup-$STAMP.db')
source.backup(target)
target.close(); source.close()
"
mv /opt/calories/data/backup-$STAMP.db "$TARGET_DIR/calories-$STAMP.db"
gzip -f "$TARGET_DIR/calories-$STAMP.db"
find "$TARGET_DIR" -name 'calories-*.db.gz' -mtime +$KEEP_DAYS -delete
echo "backup ok: $TARGET_DIR/calories-$STAMP.db.gz"
