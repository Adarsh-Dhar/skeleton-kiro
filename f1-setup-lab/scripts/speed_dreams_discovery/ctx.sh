grep -n "Merging" /work/p3.log | head
N=$(grep -n "Checking/Merging Supercars" /work/p3.log | head -1 | cut -d: -f1)
sed -n "$((N-6)),$((N+22))p" /work/p3.log | cut -c1-300
