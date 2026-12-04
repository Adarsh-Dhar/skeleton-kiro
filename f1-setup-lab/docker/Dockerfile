# F1 SETUP LAB + Speed Dreams production image (linux/amd64; emulated on Apple Silicon).
# Build context is the repository root:
#   docker build -f f1-setup-lab/docker/Dockerfile -t f1-setup-lab .
FROM --platform=linux/amd64 debian:trixie
ENV DEBIAN_FRONTEND=noninteractive

RUN printf 'Acquire::ForceIPv4 "true";\nAcquire::Retries "5";\n' > /etc/apt/apt.conf.d/99net
# plain http to deb.debian.org times out from this host; use https (bootstrap without peer verification until ca-certificates is installed)
RUN sed -i "s|http://|https://|" /etc/apt/sources.list.d/debian.sources \
 && apt-get -o Acquire::https::Verify-Peer=false update \
 && apt-get -o Acquire::https::Verify-Peer=false install -y --no-install-recommends ca-certificates \
 && apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv python3-pip \
      flatpak xvfb xauth x11-utils libgl1-mesa-dri libgl1 libglx-mesa0 \
      mesa-utils procps xmlstarlet time less file findutils curl \
    && rm -rf /var/lib/apt/lists/*
RUN flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo

# Python environment: TRIALFORGE SDK and the root db package (editable), the F1
# app's dependencies, and f1lab itself on the path (its setuptools editable
# install fails on the backend/ layout, so a .pth plays the same role).
RUN python3 -m venv /opt/venv
COPY skeleton/packages/trialforge-core /opt/trialforge-core
# COPY of a directory copies its contents: name the destination after the directory.
COPY pyproject.toml /opt/trialforge-db/pyproject.toml
COPY db /opt/trialforge-db/db
COPY f1-setup-lab/pyproject.toml /opt/f1-setup-lab/pyproject.toml
COPY f1-setup-lab/backend /opt/f1-setup-lab/backend
COPY f1-setup-lab/frontend /opt/f1-setup-lab/frontend
RUN /opt/venv/bin/pip install --no-cache-dir \
      -e /opt/trialforge-core -e /opt/trialforge-db \
      'fastapi==0.165.0' 'opentelemetry-api==1.45.2' 'uvicorn>=0.29' 'sqlalchemy>=2' 'optuna>=3.5' \
 && SITE=$(/opt/venv/bin/python -c "import site; print(site.getsitepackages()[0])") \
 && printf '%s\n' '/opt/f1-setup-lab/backend' > "$SITE/f1lab.pth" \
 && printf '#!/bin/sh\nexec python -m f1lab "$@"\n' > /opt/venv/bin/f1-setup-lab \
 && chmod +x /opt/venv/bin/f1-setup-lab

# Speed Dreams wrapper: /app -> flatpak app files, /usr/local/bin/sd launcher.
COPY f1-setup-lab/scripts/speed_dreams_discovery/sd_env.sh /opt/sd_env.sh
COPY f1-setup-lab/docker/entrypoint.sh /usr/local/bin/f1-entrypoint.sh
RUN chmod +x /usr/local/bin/f1-entrypoint.sh

ENV PATH=/opt/venv/bin:$PATH \
    SPEED_DREAMS_BIN=/usr/local/bin/sd \
    SPEED_DREAMS_DATADIR=/app/share/games/speed-dreams-2 \
    TRIALFORGE_DB=/data/trialforge.db \
    F1LAB_FRONTEND_DIR=/opt/f1-setup-lab/frontend \
    PORT=8001

EXPOSE 8001
ENTRYPOINT ["/usr/local/bin/f1-entrypoint.sh"]
