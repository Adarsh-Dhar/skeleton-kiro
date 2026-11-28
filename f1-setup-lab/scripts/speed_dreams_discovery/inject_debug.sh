. /lab/sd_env.sh
cd /work
timeout 300 sd -lc /work/ld_carTrack -s practice -x -tl 5 -ts stdout > /work/injd.log 2>&1
grep -n "Merging\|simplix/\|Loaded.*cavallo" /work/injd.log | cut -c1-260 | head -30
