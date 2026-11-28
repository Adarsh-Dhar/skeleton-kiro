echo "log lines p3: $(wc -l < /work/p3.log)"; grep -i -c "lap" /work/p3.log
grep -i "lap\|finish\|wear\|tire\|tyre\|damage" /work/p3.log | grep -v "GfParm\|pressure\|SimuV4\|wear =" | cut -c1-200 | head -15
echo "--- file tree of a run localdir (new files only)"; cd /work/ld0; find . -type f -newer /work/p1.log | sort
echo "--- sample dump of Statistics lines"; grep -c . "/work/ld0/drivers/simplix_common/racinglines/simplix/sc-cavallo-360/Statistics-Matteo Schneider.txt"
