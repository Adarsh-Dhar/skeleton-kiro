# Speed Dreams discovery lab (task 3.1). Build/run with run_lab.sh.
# Speed Dreams is not packaged in Debian/Ubuntu apt; Flathub ships x86_64 only,
# so this image is linux/amd64 (emulated on Apple Silicon).
FROM --platform=linux/amd64 debian:trixie
ENV DEBIAN_FRONTEND=noninteractive
RUN printf 'Acquire::ForceIPv4 "true";\nAcquire::Retries "5";\n' > /etc/apt/apt.conf.d/99net
# plain http to deb.debian.org times out from this host; use https (bootstrap without peer verification until ca-certificates is installed)
RUN sed -i "s|http://|https://|" /etc/apt/sources.list.d/debian.sources \
 && apt-get -o Acquire::https::Verify-Peer=false update \
 && apt-get -o Acquire::https::Verify-Peer=false install -y --no-install-recommends ca-certificates \
 && apt-get update && apt-get install -y --no-install-recommends \
      flatpak xvfb xauth x11-utils libgl1-mesa-dri libgl1 libglx-mesa0 \
      mesa-utils procps xmlstarlet python3 time less file findutils \
    && rm -rf /var/lib/apt/lists/*
RUN flatpak remote-add --system --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
WORKDIR /lab
