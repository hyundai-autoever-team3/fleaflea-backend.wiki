import http from 'k6/http';
import { check } from 'k6';

const data = JSON.parse(open('./test-data.json'));
const base = __ENV.BASE_URL;
const id = data.markets[2].marketId;
const expected = Number(__ENV.EXPECTED_STATUS || 503);
const headers = { Authorization: `Bearer ${data.accounts[0].token}` };
export const options = { vus: 1, iterations: 1, thresholds: { checks: ['rate==1'] } };
export default function () {
  const before = http.get(`${base}/api/v1/markets/${id}`, { headers }).json('title');
  const boundary = 'FleaFleaFaultBoundary';
  const title = expected === 503 ? 'fault-write-must-not-commit' : 'redis-recovered';
  const body = `--${boundary}\r\nContent-Disposition: form-data; name="title"\r\n\r\n${title}\r\n--${boundary}--\r\n`;
  const response = http.patch(`${base}/api/v1/markets/${id}`, body, {
    headers: { ...headers, 'Content-Type': `multipart/form-data; boundary=${boundary}` },
    responseCallback: http.expectedStatuses(expected),
  });
  const after = http.get(`${base}/api/v1/markets/${id}`, { headers }).json('title');
  check(response, { 'write status matches Redis state': r => r.status === expected });
  check(after, { 'write preserved or committed correctly': value => value === (expected === 503 ? before : title) });
  console.log(JSON.stringify({ expected, actual: response.status, write_duration_ms: response.timings.duration, title_before: before, title_after: after }));
}
export function handleSummary(summary) {
  return { [__ENV.SUMMARY_PATH]: JSON.stringify(summary, null, 2) };
}
