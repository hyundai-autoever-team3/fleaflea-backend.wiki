import json
import pathlib
import subprocess

root = pathlib.Path('/opt/fleaflea-perf')
result = subprocess.run(['sudo','docker','compose','exec','-T','postgres','psql','-U','postgres','-d','fleaflea_db','-At','-v','ON_ERROR_STOP=1'],
    cwd=root, input="SELECT split_part(content,':',1),count(*),count(DISTINCT (room_id,sender_id,client_message_id)) FROM chat_messages WHERE content LIKE 'chat-%:pair-%' GROUP BY 1 ORDER BY 1;",
    text=True,capture_output=True,check=True).stdout
rows = [{'run':name,'persisted':int(count),'distinct':int(distinct)} for name,count,distinct in (line.split('|') for line in result.strip().splitlines())]
(root/'results/chat-db-validation.json').write_text(json.dumps(rows,indent=2))
print('CHAT_DB_RESULTS_WRITTEN runs=' + str(len(rows)))
