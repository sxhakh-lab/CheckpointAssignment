// Target from plan.md: 1,000 evaluations/s with p99 under 50 ms.
import { check } from 'k6'
import http from 'k6/http'

const RATE = Number(__ENV.RATE || 1000)
const load = {
  executor: 'constant-arrival-rate',
  rate: RATE,
  timeUnit: '1s',
  preAllocatedVUs: 50,
  maxVUs: 300,
}

export const options = {
  scenarios: {
    warmup: { ...load, duration: '5s' },
    main: { ...load, startTime: '5s', duration: '30s' },
  },
  thresholds: {
    'http_req_duration{scenario:main}': ['p(99)<50'],
    'http_req_failed{scenario:main}': ['rate==0'],
    'dropped_iterations{scenario:main}': ['count==0'], // otherwise the rate wasn't reached
  },
  summaryTrendStats: ['med', 'p(95)', 'p(99)', 'max'],
}

const pick = (values) => values[Math.floor(Math.random() * values.length)]

export default function () {
  const flag = pick(['new-checkout', 'dark-mode', 'beta-reports'])
  const env = pick(['dev', 'staging', 'prod'])
  const tenant = pick(['acme', 'globex', 'initech'])
  const response = http.get(
    `${__ENV.BASE_URL}/api/v1/evaluate?flag_key=${flag}&environment=${env}&tenant_id=${tenant}`,
    { tags: { name: 'evaluate' } },
  )
  check(response, { 'status is 200': (r) => r.status === 200 })
}
