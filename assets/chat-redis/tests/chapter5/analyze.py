import collections
import datetime
import json
import pathlib
import sys

root = pathlib.Path(sys.argv[1])
runs = []
windows = []

def percentile(values, fraction):
    values = sorted(values)
    index = (len(values) - 1) * fraction
    lower = int(index)
    upper = min(lower + 1, len(values) - 1)
    return round(values[lower] + (values[upper] - values[lower]) * (index - lower), 2)

for path in sorted(root.glob('runner/results/chat187/*.json')):
    summary = json.loads(path.read_text())
    if 'metrics' not in summary:
        continue
    metrics = summary['metrics']
    def count(name):
        return metrics.get(name, {}).get('values', {}).get('count', 0)
    row = {'run': path.stem,
           'duration_seconds': summary.get('state', {}).get('testRunDurationMs', 0) / 1000,
           'sent': count('chat_message_sent'),
           'acknowledged': count('chat_message_acknowledged'),
           'live_received': count('chat_message_received'),
           'rest_recovered': count('chat_recovered_messages'),
           'duplicates': count('chat_duplicates'),
           'out_of_order': count('chat_out_of_order'),
           'socket_errors': count('chat_socket_errors'),
           'business_errors': count('chat_business_errors'),
           'unexpected_disconnects': count('chat_unexpected_disconnects'),
           'reconnections': count('chat_reconnections'),
           'completed_pairs': count('chat_completed_pairs'),
           'recovery_rate': metrics.get('chat_recovery_succeeded', {}).get('values', {}).get('rate'),
           'latency': metrics.get('chat_relay_latency_ms', {}).get('values', {}),
           'failed_thresholds': [name for name, value in metrics.items()
                                 if any(not item['ok'] for item in value.get('thresholds', {}).values())]}
    exit_path = path.with_suffix('.exit')
    row['exit_code'] = int(exit_path.read_text()) if exit_path.exists() else None
    runs.append(row)
    raw_path = path.with_name(path.stem + '-raw.jsonl')
    if not raw_path.exists():
        continue
    start = None
    grouped = collections.defaultdict(lambda: {'latency': [], 'sent': 0, 'acknowledged': 0, 'live_received': 0})
    for line in raw_path.open():
        point = json.loads(line)
        if point.get('type') != 'Point':
            continue
        data = point['data']
        timestamp = datetime.datetime.fromisoformat(data['time'].replace('Z', '+00:00')).timestamp()
        if start is None:
            start = timestamp
            row['start_timestamp'] = start
        bucket = int((timestamp - start) // 300)
        if point['metric'] == 'chat_relay_latency_ms':
            grouped[bucket]['latency'].append(data['value'])
        key = {'chat_message_sent': 'sent', 'chat_message_acknowledged': 'acknowledged',
               'chat_message_received': 'live_received'}.get(point['metric'])
        if key:
            grouped[bucket][key] += data['value']
    for bucket, data in sorted(grouped.items()):
        if not data['latency']:
            continue
        windows.append({'run': path.stem, 'from_minute': bucket * 5,
                        'to_minute': (bucket + 1) * 5,
                        'p95_ms': percentile(data.pop('latency'), .95), **data})

result = {'commit': 'ac776e0685fdd0868d1da76f90d4961f4981885c',
          'runs': runs, 'five_minute_windows': windows}
(root / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
print(json.dumps(result, ensure_ascii=False, indent=2))
