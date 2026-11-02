"""Read-only SSH resource checks before member 1 jobs. Never stops other jobs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import subprocess


REMOTE_PROBE = r'''
import csv, io, json, os, shutil, subprocess
result = {'hostname': os.uname().nodename, 'cpus': os.cpu_count(), 'load_1m': os.getloadavg()[0],
          'home': os.path.expanduser('~'), 'disk_free_gib': shutil.disk_usage(os.path.expanduser('~')).free/1024**3}
memory = dict(line.split(':', 1) for line in open('/proc/meminfo'))
result['available_ram_gib'] = int(memory['MemAvailable'].split()[0])/1024**2
command = ['nvidia-smi','--query-gpu=index,name,memory.total,memory.free,utilization.gpu','--format=csv,noheader,nounits']
query = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=15)
result['gpus'] = []
if query.returncode == 0:
    for row in csv.reader(io.StringIO(query.stdout)):
        result['gpus'].append(dict(zip(['index','name','total_mib','free_mib','utilization_percent'],
                                      [int(row[0]),row[1].strip(),int(row[2]),int(row[3]),int(row[4])])))
result['workspace_exists'] = os.path.isdir(os.path.join(result['home'], 'med3d-member1'))
print(json.dumps(result))
'''


def probe(host):
    if not host or any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for char in host):
        raise ValueError("Use a configured SSH host alias.")
    try:
        result = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", host, "python3 -"],
                                input=REMOTE_PROBE, capture_output=True, text=True, timeout=45)
        if result.returncode:
            return {"host": host, "reachable": False, "error": result.stderr.strip()[:300]}
        return {"host": host, "reachable": True, **json.loads(result.stdout)}
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        return {"host": host, "reachable": False, "error": str(exc)}


def choose_idle(reports, *, min_free_mib=8192, max_utilization=10):
    candidates = []
    for report in reports:
        if not report.get("reachable") or report["disk_free_gib"] < 20 or report["available_ram_gib"] < 8:
            continue
        load = report["load_1m"] / max(report["cpus"], 1)
        if load > .8:
            continue
        for gpu in report["gpus"]:
            if gpu["free_mib"] >= min_free_mib and gpu["utilization_percent"] <= max_utilization:
                candidates.append((load, gpu["utilization_percent"], -gpu["free_mib"], report["host"], gpu["index"]))
    if not candidates:
        return None
    _, _, _, host, gpu = min(candidates)
    return {"host": host, "gpu": gpu, "status": "resource_candidate",
            "next_step": "Recheck resources and the private Python environment immediately before launching."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hosts", nargs="+", default=["teacher-server", "teacher-server2"])
    args = parser.parse_args()
    with ThreadPoolExecutor(max_workers=len(args.hosts)) as pool:
        reports = list(pool.map(probe, args.hosts))
    print(json.dumps({"servers": reports, "recommended": choose_idle(reports),
                      "policy": "Datasets/weights/full outputs stay on the selected server. No job preemption."}, indent=2))


if __name__ == "__main__":
    main()
