# Sourced inside the lab container. Emulates the Flatpak sandbox without bwrap
# (bwrap fails under amd64 emulation on Apple Silicon): /app -> app files and
# the freedesktop runtime libraries on the library path.
FP=/var/lib/flatpak
APPF=$FP/app/org.speed_dreams.SpeedDreams/x86_64/stable/active/files
RTF=$FP/runtime/org.freedesktop.Platform/x86_64/24.08/active/files
GLF=$FP/runtime/org.freedesktop.Platform.GL.default/x86_64/24.08extra/active/files
[ -e /app ] || ln -s "$APPF" /app
SD_LIBPATH=/app/lib:$RTF/lib/x86_64-linux-gnu:$RTF/lib:$GLF/lib/x86_64-linux-gnu
export LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe
# run through the runtime's own dynamic loader so host and runtime glibc are not mixed
# '--version' is filtered to the single version line: the simulator prefixes every log
# line with a timestamp ("00:00:00.000 ...") that would otherwise be read as the version.
cat > /usr/local/bin/sd <<WRAP
#!/bin/sh
if [ "\$1" = "--version" ]; then
  $RTF/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2 --library-path $SD_LIBPATH /app/games/speed-dreams-2 "\$@" 2>&1 \\
    | grep -m1 -o 'Speed Dreams v[0-9][0-9.]*'
  exit \$?
fi
exec $RTF/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2 --library-path $SD_LIBPATH /app/games/speed-dreams-2 "\$@"
WRAP
chmod +x /usr/local/bin/sd
