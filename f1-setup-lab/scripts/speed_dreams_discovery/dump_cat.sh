D=/app/share/games/speed-dreams-2
echo "=== category Supercars.xml (adjustable)"; python3 /lab/list_params.py $D/cars/categories/Supercars.xml only
echo "=== DEBUG2.xml head"; sed -n 1,40p /work/ld0/DEBUG2.xml | cut -c1-160
echo "=== model sections"; grep -o '<section name="[^"]*"' $D/cars/models/sc-cavallo-360/sc-cavallo-360.xml | sort | uniq -c | sort -rn | head -60
