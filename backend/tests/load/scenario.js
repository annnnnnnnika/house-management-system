import http from 'k6/http';
import exec from 'k6/execution';
import { check } from 'k6';

const base = __ENV.HMS_LOAD_BASE_URL || 'http://127.0.0.1:18081';

export function setup() {
  if (!/^http:\/\/(127\.0\.0\.1|localhost):[0-9]+$/.test(base)) {
    throw new Error('Use an isolated local HMS instance');
  }
  if (!__ENV.HMS_LOAD_PASSWORD) {
    throw new Error('Set HMS_LOAD_PASSWORD for the benchmark user');
  }
  const login = http.post(`${base}/v1/auth/token`, JSON.stringify({
    email: 'load@hms.example',
    password: __ENV.HMS_LOAD_PASSWORD,
  }), { headers: { 'Content-Type': 'application/json' } });
  if (login.status !== 200 || !login.json('access_token')) {
    throw new Error(`Benchmark login failed with HTTP ${login.status}`);
  }
  const headers = { Authorization: `Bearer ${login.json('access_token')}` };
  const response = http.get(`${base}/v1/me/accounts?limit=100`, { headers });
  if (response.status !== 200 || response.json('items').length !== 100) {
    throw new Error('Expected 100 accessible benchmark accounts');
  }
  return { headers, accounts: response.json('items').map((account) => account.id) };
}

export function readCharges(data) {
  const id = data.accounts[exec.scenario.iterationInTest % data.accounts.length];
  const res = http.get(`${base}/v1/accounts/${id}/charges?limit=20`, {
    headers: data.headers,
    redirects: 0,
    tags: { name: 'GET /v1/accounts/{id}/charges', phase: exec.scenario.name },
  });
  check(res, {
    'ten visible charges': (r) => r.status === 200 && r.json('items').length === 10,
  }, { phase: exec.scenario.name });
}
