. /lab/sd_env.sh
for k in 1 2 3 4; do sh /lab/measure_3_2.sh tmpl 3 2>&1 | tail -1 | grep -q ready && break; done; ls /work/tmpl_3/drivers/simplix/simplix.xml
sh /lab/measure_3_2.sh one base 3
for V in "0 0 0.66 0.80 df1" "0 0 0.76 0.90 df2" "0 0 1.0 1.0 dfmax2" "0 0 0.46 0.60 dfm1" "0 0 0.56 0.70 dfbase"; do
 set -- $V
 sh /lab/mk_datadir.sh /work/dd_x
 F=/work/dd_$5_src; 
 M=/work/dd_x/cars/models/sc-cavallo-360/sc-cavallo-360.xml
 sed -i "s|name=\"front Clift\" val=\"0.56\"|name=\"front Clift\" val=\"$3\"|; s|name=\"rear Clift\" val=\"0.70\"|name=\"rear Clift\" val=\"$4\"|" $M
 grep -n "Clift" $M
 TAG=$5; LD=/work/ld_$TAG; rm -rf $LD; cp -r /work/tmpl_3 $LD
 cd /work; timeout 300 sd -lc $LD -dd /work/dd_x -s practice -x -tl 3 -ts stdout > /work/run_$TAG.log 2>&1; echo exit=$?
 R=$(ls $LD/results/practice/*.xml); grep -E 'name="(time|top speed|damages)"' $R | sed 's/.*name="\([a-z ]*\)".*val="\([^"]*\)".*/\1=\2/' | tr '\n' ' '; echo; grep -c "eliminated" /work/run_$TAG.log
done
