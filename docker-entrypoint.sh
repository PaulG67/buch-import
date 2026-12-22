#!/bin/sh
set -eu

PUID="${PUID:-99}"
PGID="${PGID:-100}"

if ! getent group "${PGID}" >/dev/null 2>&1; then
  groupadd -g "${PGID}" app || true
fi
if ! getent passwd "${PUID}" >/dev/null 2>&1; then
  useradd -u "${PUID}" -g "${PGID}" -M -s /usr/sbin/nologin app || true
fi

mkdir -p "${CONFIG_DIR:-/config}"
chown "${PUID}:${PGID}" "${CONFIG_DIR:-/config}" || true

exec gunicorn "app.main:app" \
    --bind "0.0.0.0:${PORT:-8796}" \
    --workers 1 \
    --threads 8 \
    --timeout 180 \
    --access-logfile - \
    --error-logfile -
