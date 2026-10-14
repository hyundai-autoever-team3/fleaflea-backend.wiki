import base64
import hashlib
import hmac
import json
import os
import pathlib
import subprocess
import time
import urllib.request

ROOT = pathlib.Path('/opt/fleaflea-perf')
os.chdir(ROOT)
os.umask(0o077)
environment = dict(line.split('=', 1) for line in (ROOT / '.env').read_text().splitlines() if '=' in line and not line.startswith('#'))

def query(sql):
    return subprocess.run(['sudo', 'docker', 'compose', 'exec', '-T', 'postgres', 'psql', '-U', 'postgres',
                           '-d', 'fleaflea_db', '-At', '-v', 'ON_ERROR_STOP=1'], input=sql, text=True,
                          check=True, capture_output=True).stdout.strip()

def token(member_id, lifetime):
    encode = lambda value: base64.urlsafe_b64encode(json.dumps(value, separators=(',', ':')).encode()).decode().rstrip('=')
    now = int(time.time())
    key = environment['JWT_SECRET'].encode()
    algorithm, digest = ('HS512', hashlib.sha512) if len(key) >= 64 else ('HS384', hashlib.sha384) if len(key) >= 48 else ('HS256', hashlib.sha256)
    unsigned = encode({'alg': algorithm, 'typ': 'JWT'}) + '.' + encode({'sub': str(member_id), 'type': 'ACCESS', 'iat': now, 'exp': now + lifetime})
    signature = hmac.new(key, unsigned.encode(), digest).digest()
    return unsigned + '.' + base64.urlsafe_b64encode(signature).decode().rstrip('=')

query("""
INSERT INTO members(email,password,nickname,created_at,updated_at)
SELECT 'chat-k6-' || number || '@example.test', COALESCE((SELECT password FROM members LIMIT 1),'fixture-unused-password'),
       'chat-k6-' || number, NOW(), NOW() FROM generate_series(1,800) AS number
ON CONFLICT (email) DO NOTHING;
INSERT INTO friendships(requester_id,addressee_id,status,created_at,updated_at)
SELECT sender.member_id, receiver.member_id, 'ACCEPTED', NOW(), NOW()
FROM generate_series(1,400) AS number
JOIN members sender ON sender.email='chat-k6-' || (number*2-1) || '@example.test'
JOIN members receiver ON receiver.email='chat-k6-' || (number*2) || '@example.test'
WHERE NOT EXISTS (SELECT 1 FROM friendships f WHERE f.requester_id=sender.member_id AND f.addressee_id=receiver.member_id AND f.status='ACCEPTED');
INSERT INTO chat_rooms(member_low_id,member_high_id,low_last_read_id,high_last_read_id,created_at,updated_at)
SELECT LEAST(sender.member_id,receiver.member_id), GREATEST(sender.member_id,receiver.member_id),0,0,NOW(),NOW()
FROM generate_series(1,400) AS number
JOIN members sender ON sender.email='chat-k6-' || (number*2-1) || '@example.test'
JOIN members receiver ON receiver.email='chat-k6-' || (number*2) || '@example.test'
ON CONFLICT (member_low_id,member_high_id) DO NOTHING;
""")
rows = query("""SELECT number,sender.member_id,receiver.member_id,room.id FROM generate_series(1,400) AS number
JOIN members sender ON sender.email='chat-k6-' || (number*2-1) || '@example.test'
JOIN members receiver ON receiver.email='chat-k6-' || (number*2) || '@example.test'
JOIN chat_rooms room ON room.member_low_id=LEAST(sender.member_id,receiver.member_id)
AND room.member_high_id=GREATEST(sender.member_id,receiver.member_id) ORDER BY number;""")
pairs = []
for row in rows.splitlines():
    index, sender, receiver, room = map(int, row.split('|'))
    pairs.append({'roomId': room, 'sender': {'memberId': sender, 'token': token(sender, 7200)},
                  'receiver': {'memberId': receiver, 'token': token(receiver, 7200), 'shortToken': token(receiver, 30)}})
path = ROOT / 'chat187' / 'chat-data.json'
path.write_text(json.dumps({'pairs': pairs}))
path.chmod(0o600)
first = pairs[0]
request = urllib.request.Request(f"http://127.0.0.1:8080/api/v1/chat/rooms/{first['roomId']}",
                                 headers={'Authorization': 'Bearer ' + first['sender']['token']})
with urllib.request.urlopen(request, timeout=15) as response:
    assert response.status == 200
print(f'CHAT_FIXTURE_READY pairs={len(pairs)} verified_room_access=true')
