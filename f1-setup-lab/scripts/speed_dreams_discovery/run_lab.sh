#!/bin/sh
# Host-side driver for the Speed Dreams discovery lab (Docker Desktop, Apple Silicon ok).
# usage: run_lab.sh build|install|start|baseline|shell|stop|clean
# Scratch output goes to ./out. The Flatpak install lives in the docker volume sd-flatpak.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
case "$1" in
  build)    docker build -t sd-discovery -f "$HERE/Dockerfile" "$HERE" ;;
  install)  docker volume create sd-flatpak >/dev/null
            docker run --rm --privileged -v sd-flatpak:/var/lib/flatpak sd-discovery sh -c \
              'flatpak install --system -y --noninteractive flathub org.speed_dreams.SpeedDreams; flatpak info org.speed_dreams.SpeedDreams' ;;
  start)    docker run -d --name sd-lab -v sd-flatpak:/var/lib/flatpak -v "$HERE":/lab sd-discovery sleep 7200 ;;
  baseline) docker exec sd-lab sh /lab/baseline_run.sh "${2:-3}" ;;
  shell)    docker exec -it sd-lab sh ;;
  stop)     docker rm -f sd-lab ;;
  clean)    docker rm -f sd-lab 2>/dev/null || true; docker volume rm sd-flatpak; docker rmi sd-discovery ;;
  *) echo "usage: $0 build|install|start|baseline|shell|stop|clean"; exit 2 ;;
esac
