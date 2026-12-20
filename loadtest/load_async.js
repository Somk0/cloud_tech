import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE_URL = (__ENV.BASE_URL || 'http://localhost:8000').replace(/\/$/, '');
const RUN_ID = Math.random().toString(36).slice(2, 8);

export const options = {
  stages: [
    { duration: '1m', target: 30 },
    { duration: '3m', target: 30 },
    { duration: '1m', target: 0 },
  ],
};

let token = null;

export default function () {
  if (!token) {
    const r = http.post(
      `${BASE_URL}/api/auth/register`,
      JSON.stringify({ username: `aq_${RUN_ID}_${__VU}`, password: 'pass1234' }),
      { headers: { 'Content-Type': 'application/json' } }
    );
    if (r.status !== 201) { sleep(1); return; }
    token = r.json('access_token');
  }

  const res = http.post(
    `${BASE_URL}/api/tasks/async`,
    JSON.stringify({ title: `async-${__VU}-${__ITER}` }),
    { headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` } }
  );
  check(res, { '202 Accepted': (r) => r.status === 202 });
  sleep(0.2);
}
