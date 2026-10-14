import datetime
import json
import pathlib
import subprocess
import time
import urllib.request

root = pathlib.Path('/opt/fleaflea-perf')
output = root / 'results/chat187-server'
output.mkdir(parents=True, exist_ok=True)

def capture(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=12)
        return {'code': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr}
    except Exception as error:
        return {'error': str(error)}

cpu = subprocess.Popen(['mpstat', '-P', 'ALL', '5'], stdout=(output / 'cpu.txt').open('w'))
memory = subprocess.Popen(['vmstat', '5'], stdout=(output / 'memory.txt').open('w'))
deadline = time.monotonic() + 5400
try:
    with (output / 'samples.jsonl').open('a', buffering=1) as stream:
        while time.monotonic() < deadline and not (root / 'chat187/STOP').exists():
            sample = {'time': datetime.datetime.now(datetime.timezone.utc).isoformat()}
            sample['containers'] = capture(['sudo', 'docker', 'stats', '--no-stream', '--format', '{{json .}}'])
            sample['redis'] = capture(['sudo', 'docker', 'exec', 'fleaflea-gcp-perf-redis-1',
                                       'sh', '-c', 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli INFO'])
            sample['postgres'] = capture(['sudo', 'docker', 'exec', 'fleaflea-gcp-perf-postgres-1',
                                          'psql', '-U', 'postgres', '-d', 'fleaflea_db', '-At', '-c',
                                          'SELECT state,count(*) FROM pg_stat_activity GROUP BY state;'])
            for slot, port in [('a', 18081), ('b', 18083)]:
                try:
                    with urllib.request.urlopen(f'http://127.0.0.1:{port}/actuator/prometheus', timeout=4) as response:
                        metrics = response.read().decode()
                    sample['jvm_' + slot] = '\n'.join(line for line in metrics.splitlines()
                        if line.startswith(('jvm_', 'process_', 'system_cpu_', 'hikaricp_', 'spring_websocket_', 'tomcat_')))
                except Exception as error:
                    sample['jvm_' + slot] = {'error': str(error)}
            stream.write(json.dumps(sample) + '\n')
            time.sleep(10)
finally:
    cpu.terminate()
    memory.terminate()
