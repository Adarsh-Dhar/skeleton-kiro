#!/bin/sh
# Container entrypoint for F1 SETUP LAB + Speed Dreams (one Linux amd64 image).
# 1. Installs Speed Dreams from Flathub on first start (persisted in the sd-flatpak volume).
# 2. Creates /app and the /usr/local/bin/sd wrapper (sd_env.sh) that SPEED_DREAMS_BIN points to.
# 3. Migrates the root database, then serves the API + frontend on 0.0.0.0:8001.
set -e

if [ ! -e /var/lib/flatpak/app/org.speed_dreams.SpeedDreams ]; then
    echo "f1: Speed Dreams not installed yet; installing from Flathub (first run only) ..."
    flatpak install --system -y --noninteractive flathub org.speed_dreams.SpeedDreams
fi

. /opt/sd_env.sh

mkdir -p /data
python -m db.migrate --db "$TRIALFORGE_DB"

exec f1-setup-lab --host 0.0.0.0 --port "${PORT:-8001}"
