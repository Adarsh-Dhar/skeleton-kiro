# Task 3.2 measurements, run inside the lab container (sd-lab).
# usage: measure_3_2.sh tmpl <laps>            build warmed template /work/tmpl_<laps>
#        measure_3_2.sh one <tag> <laps> [seedenv]   one isolated run (own localdir + datadir); prints a RESULT line
# RESULT line: tag, exit, wall seconds (date based, ms), lap times, top speeds, damages, md5 of the lap values
. /lab/sd_env.sh
mkdir -p /work
case "$1" in
tmpl)
  L=$2; T=/work/tmpl_$L; rm -rf $T
  for i in 1 2; do timeout 120 sd -lc $T -s practice -x -ts stdout > /work/init_${L}_$i.log 2>&1; done
  python3 /lab/make_raceman.py $T practice $L; rm -rf $T/results; echo "template $T ready" ;;
one)
  TAG=$2; L=$3; T=/work/tmpl_$L; LD=/work/ld_$TAG; DD=/work/dd_$TAG
  rm -rf $LD; cp -r $T $LD
  sh /lab/mk_datadir.sh $DD
  S=$(date +%s.%N 2>/dev/null || date +%s)
  cd /work
  timeout ${TMO:-600} sd -lc $LD -dd $DD -s practice -x $EXTRA -tl 3 -ts stdout > /work/run_$TAG.log 2>&1
  EC=$?
  E=$(date +%s.%N 2>/dev/null || date +%s)
  R=$(ls $LD/results/practice/*.xml 2>/dev/null | head -1)
  if [ -n "$R" ]; then
    V=$(grep -E 'name="(time|top speed|damages)"' $R | sed 's/.*name="\([a-z ]*\)".*val="\([^"]*\)".*/\1=\2/' | tr '\n' ' ')
    H=$(echo "$V" | md5sum | cut -c1-8)
  else V="NO_RESULT"; H=none; fi
  W=$(python3 -c "print(round($E-$S,3))")
  echo "RESULT tag=$TAG exit=$EC wall=$W hash=$H $V" ;;
esac
