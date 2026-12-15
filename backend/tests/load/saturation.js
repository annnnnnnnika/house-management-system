import { readCharges, setup } from './scenario.js';

export { setup };
export default readCharges;

export const options = {
  scenarios: {
    saturation: {
      executor: 'ramping-arrival-rate',
      startRate: 20,
      timeUnit: '1s',
      preAllocatedVUs: 40,
      maxVUs: 200,
      stages: [
        { target: 20, duration: '10s' },
        { target: 100, duration: '20s' },
        { target: 250, duration: '20s' },
        { target: 500, duration: '20s' },
      ],
    },
  },
};
