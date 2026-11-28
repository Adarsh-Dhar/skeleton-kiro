# Runs the confirmed non-interactive session (task 3.1) inside the lab container.
# usage (in container): sh /lab/baseline_run.sh [laps]
. /lab/sd_env.sh
LAPS=${1:-3}; LD=/work/ld_baseline
rm -rf $LD; mkdir -p /work
# an empty localdir needs a warm-up: run 1 copies default config, run 2 generates the robot driver lists; both end with "No competitor" (expected, exit code still 0)
# (observed: warm-up with "-tl 3" leaves the robot list empty, so warm-up uses the default trace level)
for i in 1 2; do sd -lc $LD -s practice -x -ts stdout > /work/init$i.log 2>&1; done
python3 /lab/make_raceman.py $LD practice $LAPS
cd /work
/usr/bin/time -f "wall=%e s" sd -lc $LD -s practice -x -tl 3 -ts stdout > /work/baseline.log 2>&1
echo "exit=$?"; tail -1 /work/baseline.log
cat $LD/results/practice/*.xml
