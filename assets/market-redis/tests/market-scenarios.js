import http from 'k6/http';
import { check } from 'k6';
import { Counter, Rate } from 'k6/metrics';
import execution from 'k6/execution';

const data = JSON.parse(open('./test-data.json'));
const base = __ENV.BASE_URL;
const mode = __ENV.MODE || 'journey';
const owner = data.accounts[0].token;
const member = data.accounts[6].token;
const newcomer = data.accounts[7].token;
const preserved = new Rate('concurrent_changes_preserved');
const lost = new Counter('lost_updates');
const failedPairs = new Counter('failed_update_pairs');
const unexpected = new Counter('unexpected_responses');

export const options = {
  scenarios: { scenario: mode === 'mixed'
    ? { executor: 'constant-arrival-rate', rate: Number(__ENV.RATE || 100), timeUnit: '1s', preAllocatedVUs: 100, maxVUs: 200, duration: '60s', gracefulStop: '15s' }
    : { executor: 'shared-iterations', vus: 1, iterations: mode === 'lostupdate' ? 100 : 20, maxDuration: '180s' } },
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(95)', 'p(99)'],
  thresholds: { checks: ['rate>0.99'] },
};

function params(token, statuses, contentType) {
  return { headers: { Authorization: `Bearer ${token}`, ...(contentType ? { 'Content-Type': contentType } : {}) }, responseCallback: http.expectedStatuses(...statuses) };
}
function form(payload) {
  const boundary = 'FleaFleaScenarioBoundary';
  return { body: Object.entries(payload).map(([key, value]) => `--${boundary}\r\nContent-Disposition: form-data; name="${key}"\r\n\r\n${value}\r\n`).join('') + `--${boundary}--\r\n`, type: `multipart/form-data; boundary=${boundary}` };
}
function send(method, path, token, payload, expected, multipart = false) {
  const body = payload === null ? null : multipart ? form(payload) : { body: JSON.stringify(payload), type: 'application/json' };
  const response = http.request(method, base + path, body ? body.body : null, params(token, [expected], body ? body.type : null));
  const ok = check(response, { [method + ' ' + path.replace(/\d+/g, ':id') + ' expected ' + expected]: r => r.status === expected });
  if (!ok) unexpected.add(1);
  return response;
}

export default function () {
  const id = data.markets[2].marketId;
  if (mode === 'mixed') {
    const iteration = execution.scenario.iterationInTest;
    if (iteration % 5 === 0) send('PATCH', `/api/v1/markets/${id}`, owner, { title: 'mixed workload' }, 200, true);
    else send('GET', `/api/v1/markets/${id}${iteration % 2 ? '' : '/members'}`, owner, null, 200);
    return;
  }
  if (mode === 'lostupdate') {
    const title = 'concurrent-title-' + __ITER;
    const description = 'concurrent-description-' + __ITER;
    send('PATCH', `/api/v1/markets/${id}`, owner, { title: 'initial', description: 'initial' }, 200, true);
    const titleForm = form({ title });
    const descriptionForm = form({ description });
    const responses = http.batch([
      ['PATCH', `${base}/api/v1/markets/${id}`, titleForm.body, params(owner, [200], titleForm.type)],
      ['PATCH', `${base}/api/v1/markets/${id}`, descriptionForm.body, params(owner, [200], descriptionForm.type)],
    ]);
    const result = send('GET', `/api/v1/markets/${id}`, owner, null, 200).json();
    const writesSucceeded = responses.every(r => r.status === 200);
    const fieldsRetained = result.title === title && result.description === description;
    const ok = writesSucceeded && fieldsRetained;
    preserved.add(ok);
    if (writesSucceeded && !fieldsRetained) lost.add(1);
    if (!writesSucceeded) failedPairs.add(1);
    check(writesSucceeded, { 'both concurrent writes accepted': value => value });
    check(ok, { 'both concurrent changes retained': value => value });
    return;
  }
  const created = send('POST', '/api/v1/markets', owner, { title: 'scenario market' }, 201, true);
  if (created.status !== 201) return;
  const market = created.json();
  send('POST', '/api/v1/market-members', member, { inviteCode: market.inviteCode }, 201);
  send('GET', `/api/v1/markets/${market.marketId}`, member, null, 200);
  const rotated = send('POST', `/api/v1/markets/${market.marketId}/invitation`, owner, null, 200);
  if (rotated.status === 200) {
    send('POST', '/api/v1/market-members', newcomer, { inviteCode: market.inviteCode }, 404);
    send('POST', '/api/v1/market-members', newcomer, { inviteCode: rotated.json('inviteCode') }, 201);
    send('DELETE', `/api/v1/markets/${market.marketId}/members/me`, newcomer, null, 204);
  }
  send('DELETE', `/api/v1/markets/${market.marketId}/members/me`, member, null, 204);
  send('DELETE', `/api/v1/markets/${market.marketId}`, owner, null, 204);
  send('GET', `/api/v1/markets/${market.marketId}`, owner, null, 404);
}

export function handleSummary(summary) {
  return { [__ENV.SUMMARY_PATH]: JSON.stringify(summary, null, 2) };
}
