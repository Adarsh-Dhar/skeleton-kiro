# usage: inject_test.sh <name> <override-relative-path> <xml-body-file>
. /lab/sd_env.sh
N=$1; REL=$2; BODY=$3
rm -rf /work/ld_$N; cp -r /work/ld0 /work/ld_$N
rm -rf /work/ld_$N/results /work/ld_$N/DEBUG*.xml
mkdir -p "/work/ld_$N/$(dirname $REL)"
cp "$BODY" "/work/ld_$N/$REL"
cd /work
timeout 300 sd -lc /work/ld_$N -s practice -x -tl 3 -ts stdout > /work/inj_$N.log 2>&1
echo "$N exit=$?"
grep -i "pressure tire simu\|Merging\|mass\|setup" /work/inj_$N.log | cut -c1-200 | head -12
grep -E 'best lap time|top speed|damages' /work/ld_$N/results/practice/*.xml
