import collections
import datetime
import json
import pathlib
import sys

path = pathlib.Path('/opt/fleaflea-perf/results/chat187') / (sys.argv[1] + '-raw.jsonl')
counts = collections.Counter()
latencies = collections.defaultdict(list)
start = None
last = None
for line in path.open():
    try:
        point = json.loads(line)
    except json.JSONDecodeError:
        continue
    if point.get('type') != 'Point':
        continue
    metric = point['metric']
    data = point['data']
    timestamp = datetime.datetime.fromisoformat(data['time'].replace('Z', '+00:00')).timestamp()
    if start is None:
        start = timestamp
    last = timestamp
    if metric.startswith('chat_') and metric != 'chat_relay_latency_ms':
        if metric.endswith(('_sent', '_acknowledged', '_received', '_errors', '_duplicates', '_disconnects', '_reconnections')):
            counts[metric] += data['value']
    if metric == 'chat_relay_latency_ms':
        latencies[int((timestamp - start) // 60)].append(data['value'])

def percentile(values, fraction):
    values = sorted(values)
    index = (len(values) - 1) * fraction
    lower = int(index)
    upper = min(lower + 1, len(values) - 1)
    return round(values[lower] + (values[upper] - values[lower]) * (index - lower), 2)

print(json.dumps({'elapsed_seconds': round((last or 0) - (start or 0)),
                  'counts': dict(counts),
                  'last_windows': [{'minute': minute, 'samples': len(values), 'p95_ms': percentile(values, .95)}
                                   for minute, values in sorted(latencies.items())[-3:]]}))
