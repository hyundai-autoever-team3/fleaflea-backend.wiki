import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Rate } from 'k6/metrics';

const data = JSON.parse(open('./test-data.json'));
const baseUrl = __ENV.BASE_URL;
const ownerToken = data.accounts[0].token;
const memberToken = data.accounts[1].token;
const mode = __ENV.MODE || 'workflow';
const expectedConflict = new Counter('expected_duplicate_conflicts');
const joined = new Counter('join_successes');
const unexpected = new Rate('unexpected_responses');
const statuses = new Counter('response_statuses');
const image = open(__ENV.IMAGE_FILE || './fixture.png', 'b');
const withImages = __ENV.WITH_IMAGES === 'true';

export const options = {
  scenarios: {
    measured: mode === 'duplicate'
      ? { executor: 'per-vu-iterations', vus: Number(__ENV.VUS || 20), iterations: 1, maxDuration: '60s' }
      : { executor: 'constant-vus', vus: Number(__ENV.VUS || 1), duration: __ENV.DURATION || '30s', gracefulStop: '15s' },
  },
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
  thresholds: { unexpected_responses: ['rate<0.01'], checks: ['rate>0.99'] },
};

function request(method, path, token, body, action, json = false, allowed = [200]) {
  const headers = { Authorization: `Bearer ${token}`, ...(json ? { 'Content-Type': 'application/json' } : {}) };
  if (body && !json && !body.coverImage) {
    const boundary = 'FleaFleaK6Boundary';
    headers['Content-Type'] = `multipart/form-data; boundary=${boundary}`;
    body = Object.entries(body).map(([key, value]) =>
      `--${boundary}\r\nContent-Disposition: form-data; name="${key}"\r\n\r\n${value}\r\n`).join('') + `--${boundary}--\r\n`;
  }
  const response = http.request(method, `${baseUrl}${path}`, body, {
    headers,
    tags: { name: action },
    responseCallback: http.expectedStatuses(...allowed),
  });
  statuses.add(1, { status: String(response.status), action });
  unexpected.add(!allowed.includes(response.status));
  check(response, { [action + ' expected status']: (result) => allowed.includes(result.status) });
  return response;
}

export default function () {
  if (mode === 'duplicate') {
    const duplicateToken = data.accounts[Number(__ENV.REP || 0) + 2].token;
    const response = request('POST', '/api/v1/market-members', duplicateToken,
      JSON.stringify({ inviteCode: data.markets[1].inviteCode }), 'duplicate_join', true, [201, 409]);
    if (response.status === 201) joined.add(1);
    if (response.status === 409) expectedConflict.add(1);
    return;
  }
  if (mode === 'hotspot') {
    request('PATCH', `/api/v1/markets/${data.markets[0].marketId}`, ownerToken,
      { title: 'same-market-concurrent-update' }, 'hotspot_update');
    sleep(0.02);
    return;
  }
  const created = request('POST', '/api/v1/markets', ownerToken,
    { title: 'isolated k6 market', description: 'performance test',
      ...(withImages ? { coverImage: http.file(image, 'fixture.png', 'image/png') } : {}) }, 'market_create', false, [201]);
  if (created.status !== 201) return;
  const market = created.json();
  const memberJoined = request('POST', '/api/v1/market-members', memberToken,
    JSON.stringify({ inviteCode: market.inviteCode }), 'market_join', true, [201]);
  request('PATCH', `/api/v1/markets/${market.marketId}`, ownerToken,
    { title: 'isolated k6 market updated',
      ...(withImages ? { coverImage: http.file(image, 'replacement.png', 'image/png') } : {}) }, 'market_update');
  request('POST', `/api/v1/markets/${market.marketId}/invitation`, ownerToken, null, 'market_reissue');
  if (memberJoined.status === 201) {
    request('DELETE', `/api/v1/markets/${market.marketId}/members/me`, memberToken, null, 'market_leave', false, [204]);
  }
  request('DELETE', `/api/v1/markets/${market.marketId}`, ownerToken, null, 'market_delete', false, [204]);
  sleep(Number(__ENV.THINK_TIME || 0.05));
}

export function handleSummary(summary) {
  return { [__ENV.SUMMARY_PATH || '/results/summary.json']: JSON.stringify(summary, null, 2) };
}
