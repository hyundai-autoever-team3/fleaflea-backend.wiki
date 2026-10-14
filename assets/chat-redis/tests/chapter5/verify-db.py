import json
import pathlib
import subprocess

root = pathlib.Path('/opt/fleaflea-perf')
sql = """
SELECT split_part(content, ':', 1), count(*),
       count(DISTINCT (room_id, sender_id, client_message_id)),
       min(created_at), max(created_at)
FROM chat_messages
WHERE content LIKE 'chat187-%:pair-%'
GROUP BY 1 ORDER BY 1;
"""
result = subprocess.run(['sudo', 'docker', 'exec', '-i', 'fleaflea-gcp-perf-postgres-1',
                         'psql', '-U', 'postgres', '-d', 'fleaflea_db', '-At',
                         '-v', 'ON_ERROR_STOP=1'], input=sql, text=True,
                        capture_output=True, check=True)
rows = []
for line in result.stdout.strip().splitlines():
    run, count, distinct, first, last = line.split('|')
    rows.append({'run': run, 'persisted': int(count), 'distinct': int(distinct),
                 'first_created': first, 'last_created': last})
path = root / 'results/chat187-server/db-validation.json'
path.write_text(json.dumps(rows, indent=2))
print(json.dumps(rows))
