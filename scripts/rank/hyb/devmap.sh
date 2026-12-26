ps -u s24124 -o pid=,ppid=,args= | grep "hybrid_arm run" | grep -v grep | while read p pp rest; do
  [ "$(cat /proc/$pp/comm 2>/dev/null)" = slurm_script ] || continue
  j=$(grep -o "job_[0-9]*" /proc/$p/cgroup 2>/dev/null | head -1)
  echo "$j $(echo $rest | grep -o 'run [A-Z]* [0-9-]*')"
done | sort
