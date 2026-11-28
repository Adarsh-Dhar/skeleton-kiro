L=/app/lib/games/speed-dreams-2
S() { grep -a -o -E "[[:print:]]{5,}" "$1"; }
echo "--- telemetryv1"; S $L/modules/telemetry/telemetryv1.so | grep -i "telemetry\|\.dat\|\.csv\|%s" | head -12
echo "--- simuv5 telemetry"; S $L/modules/simu/simuv5.so | grep -i "telemetry" | head -8
echo "--- simplix telemetry"; S $L/drivers/simplix/simplix.so | grep -i "telemetr" | head -5
echo "--- standardgame result keys"; S $L/modules/racing/standardgame.so | grep -i "sector\|split\|best lap\|top speed\|wear\|damage" | sort -u | head -20
echo "--- sector/wear in libs"; for f in $L/lib/*.so $L/modules/simu/simuv5.so; do S $f | grep -i "sector time\|tire wear\|tyre wear\|wear" | head -3 | sed "s|^|$(basename $f): |"; done | head -15
