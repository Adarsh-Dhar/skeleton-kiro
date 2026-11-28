D=/app/share/games/speed-dreams-2; L=/app/lib/games/speed-dreams-2
echo "--- telemetry strings in libs"; grep -l -i "telemetry" $L/modules/*/*.so $L/lib/*.so /app/lib/*.so /app/games/speed-dreams-2 2>/dev/null | head
echo "--- sector/split in result-related strings"; strings -n 6 /app/lib/libracemantools.so 2>/dev/null | head -0
for f in $L/modules/simu/*.so $L/lib/*.so; do strings -n 5 "$f" 2>/dev/null | grep -i "sector\|split time\|wear\|tire wear\|tyre" | sed "s|^|$(basename $f): |" ; done | sort -u | head -30
echo "--- raceengine.xml"; sed -n '/<params/,$p' $D/config/raceengine.xml | head -60
echo "--- logging.xml"; sed -n '/<params/,$p' $D/config/logging.xml | head -30
echo "--- track sectors?"; grep -i "sector\|split" $D/tracks/circuit/jarama/jarama.xml | head
echo "--- module list"; ls $L/modules/*/ | head -30
