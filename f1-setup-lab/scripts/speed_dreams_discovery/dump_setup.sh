D=/app/share/games/speed-dreams-2
echo "=== ld0/DEBUG1.xml size"; wc -l /work/ld0/DEBUG1.xml /work/ld0/DEBUG2.xml
echo "=== simplix robot setup default.xml"; sed -n '/<params/,$p' $D/drivers/simplix/sc-cavallo-360/default.xml | head -150
