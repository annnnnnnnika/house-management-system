import { readCharges, setup } from './scenario.js';

export { setup };
export default readCharges;

const arrival = {
  executor: 'constant-arrival-rate',
  rate: 20,
  timeUnit: '1s',
  preAllocatedVUs: 16,
  maxVUs: 40,
};

export const options = {
  scenarios: {
    warmup: { ...arrival, duration: '30s', gracefulStop: '0s' },
    measured: { ...arrival, startTime: '30s', duration: '5m' },
  },
  thresholds: {
    'http_req_duration{phase:measured}': ['p(95)<=500'],
    'http_req_failed{phase:measured}': ['rate<0.01'],
    'checks{phase:measured}': ['rate>=0.99'],
    'dropped_iterations{scenario:measured}': ['count==0'],
  },
};
