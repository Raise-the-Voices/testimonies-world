#!/usr/bin/env bash
#
# Backs up the database and the uploaded files. Run as root by
# rtv-cases-db-backup.service every night, and by deploy.sh (database only)
# before migrations. How to restore: docs/operations.md.
#
#   $BACKUP_DIR/db-<name>-<time>.dump[.gpg]   database, kept $BACKUP_RETENTION_DAYS days
#   $BACKUP_DIR/media/                        copy of every uploaded file
#   $BACKUP_DIR/media-replaced/<time>/        earlier versions of files that changed
#
# Optional settings, in the root-owned shell file /etc/rtv-cases-backup.conf:
#   BACKUP_GPG_RECIPIENT    public key file, or a key in root's keyring. Encrypts the dumps.
#   BACKUP_SYNC_CMD         command that copies $BACKUP_DIR to another machine.
#   BACKUP_RETENTION_DAYS   default 30.
#
# Exit codes: 1 dump failed, 2 configuration, 3 backup folder not writable,
# 4 copying uploads failed, 5 off-site copy failed. With 4 and 5 the database
# dump of this run is complete.

set -euo pipefail
umask 077

APP_DIR="${APP_DIR:-/opt/rtv-cases}"
ENV_FILE="${ENV_FILE:-$APP_DIR/backend/.env}"
CONFIG_FILE="${CONFIG_FILE:-/etc/rtv-cases-backup.conf}"
BACKUP_DB_ONLY="${BACKUP_DB_ONLY:-0}"

log() { printf '[%s] %s\n' "$(date -u +'%Y-%m-%dT%H:%M:%SZ')" "$*"; }
fail() { local code=$1; shift; log "FAILED: $*" >&2; exit "$code"; }

if [[ -e "$CONFIG_FILE" ]]; then
    # shellcheck disable=SC1090
    source "$CONFIG_FILE" || fail 2 "$CONFIG_FILE has an error"
fi
BACKUP_DIR="${BACKUP_DIR:-/var/backups/rtv-cases}"
BACKUP_RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
[[ "$BACKUP_RETENTION_DAYS" =~ ^[0-9]+$ ]] || fail 2 "BACKUP_RETENTION_DAYS must be a number"

[[ -r "$ENV_FILE" ]] || fail 2 "$ENV_FILE is not readable"

# Reads one value the way Django does: last assignment wins, matching quotes
# are removed. The file is never executed, so any character is safe in it.
env_value() {
    local value
    value=$(sed -n "s/^[[:space:]]*$1[[:space:]]*=//p" "$ENV_FILE" | tail -n 1 \
        | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')
    if [[ ${#value} -ge 2 && ( "$value" == \"*\" || "$value" == \'*\' ) ]]; then
        value="${value:1:${#value}-2}"
    fi
    printf '%s' "$value"
}
# The defaults are those in settings.py, which has none for the server.
PG_HOST=$(env_value PG_HOST)
[[ -n "$PG_HOST" ]] || fail 2 "PG_HOST, the address of the database server, is not set in $ENV_FILE"
PG_PORT=$(env_value PG_PORT); PG_PORT="${PG_PORT:-5432}"
PG_DB=$(env_value PG_DB);     PG_DB="${PG_DB:-testimonies_world}"
PG_USER=$(env_value PG_USER); PG_USER="${PG_USER:-testimonies}"
PGPASSWORD=$(env_value PG_PASSWORD); export PGPASSWORD

mkdir -p "$BACKUP_DIR" 2>/dev/null || true
[[ -d "$BACKUP_DIR" && -w "$BACKUP_DIR" ]] || fail 3 "$BACKUP_DIR is not writable"
# Dumps hold every private field, so only root may read them.
chmod 0700 "$BACKUP_DIR"
find "$BACKUP_DIR" -maxdepth 1 -type f -name 'db-*' -perm /077 -exec chmod 0600 {} +

exec 9>"$BACKUP_DIR/.lock"
flock -w 900 9 || fail 1 "another backup is still running"

# ---- Database ------------------------------------------------------------

STAMP="$(date -u +'%Y%m%dT%H%M%SZ')"
NAME="db-${PG_DB}-${STAMP}.dump"
PARTIAL="$BACKUP_DIR/.partial-$NAME"
GPG_HOME=""
cleanup() {
    rm -f "$PARTIAL" "$PARTIAL.gpg"
    if [[ -n "$GPG_HOME" ]]; then rm -rf "$GPG_HOME"; fi
}
trap cleanup EXIT

log "dumping $PG_DB from $PG_HOST"
pg_dump --host="$PG_HOST" --port="$PG_PORT" --dbname="$PG_DB" --username="$PG_USER" \
    --no-password --no-owner --no-privileges --lock-wait-timeout=10s \
    --format=custom --compress=zstd:6 --file="$PARTIAL" \
    || fail 1 "pg_dump failed"
pg_restore --list "$PARTIAL" >/dev/null || fail 1 "the dump cannot be read back"

if [[ -n "${BACKUP_GPG_RECIPIENT:-}" ]]; then
    if [[ -f "$BACKUP_GPG_RECIPIENT" ]]; then
        GPG_HOME="$(mktemp -d)"
        export GNUPGHOME="$GPG_HOME"
        recipient=(--recipient-file "$BACKUP_GPG_RECIPIENT")
    else
        recipient=(--recipient "$BACKUP_GPG_RECIPIENT")
    fi
    gpg --batch --yes --quiet --trust-model always --compress-algo none \
        "${recipient[@]}" --output "$PARTIAL.gpg" --encrypt "$PARTIAL" \
        || fail 1 "encryption failed"
    mv "$PARTIAL.gpg" "$BACKUP_DIR/$NAME.gpg"
    NAME="$NAME.gpg"
else
    mv "$PARTIAL" "$BACKUP_DIR/$NAME"
fi
log "database saved: $NAME ($(du -h "$BACKUP_DIR/$NAME" | cut -f1))"

find "$BACKUP_DIR" -maxdepth 1 -type f -name "db-${PG_DB}-*" \
    -mtime "+$BACKUP_RETENTION_DAYS" -print -delete

if [[ "$BACKUP_DB_ONLY" == 1 ]]; then exit 0; fi

# ---- Uploaded files --------------------------------------------------------
# Nothing is removed from the copy when it disappears from the site.

mkdir -p "$BACKUP_DIR/media"
for folder in media public_media sensitive_media; do
    source_dir="$APP_DIR/backend/$folder"
    [[ -d "$source_dir" ]] || continue
    rsync --archive --backup --backup-dir="$BACKUP_DIR/media-replaced/$STAMP/$folder" \
        "$source_dir/" "$BACKUP_DIR/media/$folder/" \
        || fail 4 "copying $folder failed (disk full?)"
done
log "uploads copied: $(find "$BACKUP_DIR/media" -type f | wc -l) files, $(du -sh "$BACKUP_DIR/media" | cut -f1)"

# ---- Another machine -------------------------------------------------------

if [[ -n "${BACKUP_SYNC_CMD:-}" ]]; then
    export BACKUP_DIR
    bash -c "$BACKUP_SYNC_CMD" || fail 5 "the off-site copy failed"
    log "off-site copy done"
else
    log "WARNING: BACKUP_SYNC_CMD is not set, this backup exists only on this server"
fi
