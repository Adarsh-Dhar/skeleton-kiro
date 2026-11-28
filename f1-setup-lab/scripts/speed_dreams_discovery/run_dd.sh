# usage: run_dd.sh <name> <python-edit-snippet-or-empty>
. /lab/sd_env.sh
N=$1
sh /lab/mk_datadir.sh /work/dd_$N
if [ -n "$2" ]; then python3 - "$2" /work/dd_$N/cars/models/sc-cavallo-360/sc-cavallo-360.xml <<'PY'
import sys,re
snip,path=sys.argv[1],sys.argv[2]
s=open(path).read()
exec(snip)
open(path,'w').write(s)
PY
fi
rm -rf /work/ld_$N; cp -r /work/ld0 /work/ld_$N; rm -rf /work/ld_$N/results
cd /work
/usr/bin/time -f "wall=%e s" timeout 300 sd -lc /work/ld_$N -dd /work/dd_$N -s practice -x -tl 3 -ts stdout > /work/dd_$N.log 2>&1
echo "$N exit=$?"; tail -1 /work/dd_$N.log
grep -i "pressure tire simu" /work/dd_$N.log | head -1
grep -E 'best lap time|top speed' /work/ld_$N/results/practice/*.xml | tr -s ' ' | tr '\n' ' '; echo
