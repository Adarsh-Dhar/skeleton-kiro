. /lab/sd_env.sh
cd /work
timeout 300 sd -lc /work/ld0 -s practice -x -tl 5 -ts stdout > /work/p3.log 2>&1
echo EXIT=$?
grep -i "loaded\|setup\|written\|writing" /work/p3.log | grep -iv "module\|Skipping\|preview" | cut -c1-230 | grep -i "car\|setup\|result\|sc-cav\|jarama\|practice" | head -60
echo ---DEBUG1
head -30 /work/ld0/DEBUG1.xml
