import csv
import hashlib
import json
import re
import statistics
import sys
from pathlib import Path

root = Path(__file__).parent
sys.path.insert(0, str(root / 'python-packages'))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager

font_manager.fontManager.addfont('C:/Windows/Fonts/malgun.ttf')
plt.rcParams.update({'font.family': 'Malgun Gothic', 'axes.unicode_minus': False,
                     'figure.facecolor': '#f8fafc', 'axes.facecolor': '#ffffff', 'font.size': 11})
raw = root / 'chat-raw'
output = root / 'chat-analysis'
output.mkdir(exist_ok=True)
db = {row['run']: row for row in json.loads((raw / 'results/chat-db-validation.json').read_text())}
rows = []
for path in sorted((raw / 'results/chat').glob('*.json')):
    result = json.loads(path.read_text())
    metrics = result['metrics']
    def value(name, key, default=0):
        return metrics.get(name, {}).get('values', {}).get(key, default)
    failures = [name for name, metric in metrics.items() if any(not threshold['ok'] for threshold in metric.get('thresholds', {}).values())]
    match = re.fullmatch(r'chat-relay-r([123])-p(10|50|100|200)', path.stem)
    exit_path = path.with_suffix('.exit')
    acknowledged = value('chat_message_acknowledged', 'count')
    received = value('chat_message_received', 'count')
    row = dict(run=path.stem, repeat=int(match[1]) if match else None, pairs=int(match[2]) if match else value('vus_max', 'value'),
               seconds=result['state']['testRunDurationMs']/1000,
               sent=value('chat_message_sent', 'count'), acknowledged=acknowledged, received=received,
               missing=acknowledged-received, missing_pct=value('chat_missing','rate')*100,
               duplicates=value('chat_duplicates','count'), out_of_order=value('chat_out_of_order','count'),
               business_errors=value('chat_business_errors','count'), socket_errors=value('chat_socket_errors','count'),
               disconnects=value('chat_unexpected_disconnects','count'), completed_pairs=value('chat_completed_pairs','count'),
               received_per_second=value('chat_message_received','rate'),
               relay_p95_ms=value('chat_relay_latency_ms','p(95)',None), relay_p99_ms=value('chat_relay_latency_ms','p(99)',None),
               ack_p95_ms=value('chat_ack_latency_ms','p(95)',None),
               read_events=value('chat_read_received','count'), typing_events=value('chat_typing_received','count'),
               recovered=value('chat_recovered_messages','count'), recovery_rate=value('chat_recovery_succeeded','rate',None),
               expiration_rate=value('chat_token_expiration_succeeded','rate',None),
               persisted=db.get(path.stem,{}).get('persisted'), distinct=db.get(path.stem,{}).get('distinct'),
               exit_code=int(exit_path.read_text()) if exit_path.exists() else None,
               failed_thresholds=';'.join(failures))
    if row['received'] > row['acknowledged']:
        row['missing'] = None  # Do not invent a loss count when acknowledgement delivery itself failed.
    row['unacknowledged'] = row['sent']-row['acknowledged']
    row['not_live_received'] = row['sent']-row['received']
    row['unacknowledged_pct'] = 100*row['unacknowledged']/row['sent'] if row['sent'] else None
    row['not_live_received_pct'] = 100*row['not_live_received']/row['sent'] if row['sent'] else None
    rows.append(row)
matrix = [row for row in rows if row['repeat']]
if len(matrix) != 12 or len({(row['repeat'],row['pairs']) for row in matrix}) != 12:
    raise SystemExit(f'Expected 12 distinct load runs, got {len(matrix)}')
for row in rows:
    if row['persisted'] is not None and row['persisted'] != row['distinct']:
        raise SystemExit('DB contains duplicate fixture message keys')
with (output / 'chat-runs.csv').open('w',newline='',encoding='utf-8-sig') as stream:
    writer=csv.DictWriter(stream,fieldnames=rows[0].keys())
    writer.writeheader()
    writer.writerows(rows)
groups=[]
for pair_count in [10,50,100,200]:
    runs=[row for row in matrix if row['pairs']==pair_count]
    group={'pairs':pair_count,'connections':pair_count*2,'repeats':3,
           'sent':sum(row['sent'] for row in runs), 'acknowledged':sum(row['acknowledged'] for row in runs),
           'received':sum(row['received'] for row in runs), 'failed_runs':sum(bool(row['failed_thresholds']) for row in runs)}
    for field in ['relay_p95_ms','relay_p99_ms','ack_p95_ms','missing_pct','received_per_second','unacknowledged_pct','not_live_received_pct']:
        values=[row[field] for row in runs if row[field] is not None]
        group[field]=statistics.mean(values) if values else None
        group[field+'_min']=min(values) if values else None
        group[field+'_max']=max(values) if values else None
    group['duplicates']=sum(row['duplicates'] for row in runs)
    group['out_of_order']=sum(row['out_of_order'] for row in runs)
    groups.append(group)

figure, axes=plt.subplots(1,2,figsize=(13,4.8),layout='constrained')
x=[group['connections'] for group in groups]
for field,label,color in [('relay_p95_ms','수신 지연 p95','#2563eb'),('relay_p99_ms','수신 지연 p99','#d97706')]:
    means=[group[field] if group[field] is not None else float('nan') for group in groups]
    axes[0].plot(x,means,'o-',color=color,label=label,linewidth=2)
    axes[0].fill_between(x,[group[field+'_min'] if group[field+'_min'] is not None else float('nan') for group in groups],[group[field+'_max'] if group[field+'_max'] is not None else float('nan') for group in groups],color=color,alpha=.13)
axes[0].axhline(1000,color='#ef4444',linestyle='--',linewidth=1,label='p95 기준 1초')
axes[0].set(title='연결이 늘어날 때 수신까지 걸린 시간',xlabel='동시 WebSocket 연결 수',ylabel='밀리초 (ms)',xticks=x)
axes[0].legend(fontsize=9)
axes[0].grid(alpha=.15)
positions=list(range(len(groups)))
axes[1].bar([index-.18 for index in positions],[group['unacknowledged_pct'] for group in groups],width=.36,color='#d97706',label='저장 확인 미수신')
axes[1].bar([index+.18 for index in positions],[group['not_live_received_pct'] for group in groups],width=.36,color='#ef4444',label='상대 실시간 미수신')
axes[1].set(title='보낸 메시지 중 종료까지 확인하지 못한 비율',xlabel='동시 WebSocket 연결 수',ylabel='미수신 비율 (%)',xticks=positions,xticklabels=x)
axes[1].legend(fontsize=9)
axes[1].grid(axis='y',alpha=.15)
axes[1].set_ylim(0, max(1, max(max(group['unacknowledged_pct'],group['not_live_received_pct']) for group in groups)*1.2))
for index, group in enumerate(groups):
    for offset, field in [(-.18,'unacknowledged_pct'),(.18,'not_live_received_pct')]:
        axes[1].text(index+offset, group[field]+.15, f"{group[field]:.1f}%", ha='center', fontsize=9)
figure.suptitle('서로 다른 백엔드에 연결된 채팅 사용자 — GCP 외부 k6',fontsize=15,fontweight='bold')
figure.savefig(output/'chat-load-comparison.png',dpi=170)
plt.close(figure)

scenario_names=['chat-without-redis','chat-reconnect-p20','chat-redis-fault-p20']
scenarios=[next(row for row in rows if row['run']==name) for name in scenario_names]
figure,axis=plt.subplots(figsize=(9,4.8),layout='constrained')
positions=list(range(len(scenarios)))
axis.bar(positions,[row['received'] for row in scenarios],width=.55,label='실시간 수신',color='#2563eb')
axis.bar(positions,[row['recovered'] for row in scenarios],bottom=[row['received'] for row in scenarios],width=.55,label='REST로 추가 복구',color='#10b981')
for position,row in zip(positions,scenarios):
    axis.plot([position-.4,position+.4],[row['acknowledged']]*2,color='#334155',linestyle='--',linewidth=1)
    axis.text(position,row['acknowledged']+2,f"저장 확인 {row['acknowledged']}건",ha='center',fontsize=9)
    if row['received']:
        axis.text(position,row['received']/2,str(row['received']),ha='center',color='white',fontweight='bold')
    if row['recovered']:
        axis.text(position,row['received']+row['recovered']/2,str(row['recovered']),ha='center',color='#064e3b',fontweight='bold')
axis.text(0,5,'REST 복구 미실행',ha='center',fontsize=9,color='#475569')
axis.set(xticks=positions,xticklabels=['Redis 비활성·서버 분리','상대 연결 종료·재접속','Redis 중단·복구'],ylabel='메시지 수',title='실시간 전달과 저장된 메시지 복구는 별개였다')
axis.legend()
axis.grid(axis='y',alpha=.15)
figure.savefig(output/'chat-recovery-comparison.png',dpi=170)
plt.close(figure)

summary={'groups':groups,'runs':rows,'limits':[
    'Two backend containers and PostgreSQL/Redis/MinIO share one e2-standard-2 VM; generator uses a separate e2-standard-2 VM.',
    'Each backend has one CPU and 1 GiB, -Xms256m -Xmx768m. This is not production EC2 capacity.',
    'Each pair sends one message every 3 seconds with read and typing events. Rate is per pair, not an open arrival-rate workload.',
    'Pairs begin around the same time and generate periodic bursts. Run order alternates and sender server reverses on the second repeat; no long cooldown is inserted between measured runs.',
    'Receiver latency includes only live-received messages. Missing ACKs and missing live delivery are measured separately against all sent messages.',
    'The spike, three-minute sustained workload, Redis fault, reconnect and expiry scenarios each run once. Three minutes is not a long soak.',
    'p95/p99 means and ranges summarize three runs; they are not pooled percentiles.',
    'Receiver latency uses the generator VU clock for both endpoints. Sent-but-unacknowledged and acknowledged-but-unreceived are separate.',
    'Control startup warmup differs from the Redis matrix warmup; control latency is not used as a matched speed comparison.',
    'The first preparation smoke exceeded the latency threshold and was automatically repeated by an older transport wrapper. Its initial summary was overwritten; smoke is excluded from the matrix.',
    'One Redis outage and one reconnect scenario do not prove universal delivery reliability or exactly-once semantics.',
    'Fixture identities/friendships/rooms were inserted directly into isolated DB; authentication used synthetic JWTs and verified room access, not signup/login performance.',
]}
(output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'groups':groups,'failed':[row['run'] for row in rows if row['failed_thresholds']]},ensure_ascii=False,indent=2))
