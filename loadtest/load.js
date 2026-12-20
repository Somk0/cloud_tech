// Сценарій навантаження: профіль «мало записів, багато читань».
// Один віртуальний користувач в циклі: 1 запис + 9 читань.
//
// Запуск:  BASE_URL=http://<адреса> k6 run loadtest/load.js
// Параметри (змінні середовища):
//   BASE_URL  - адреса сервісу (за замовчуванням http://localhost:8000)
//   VUS       - N, кількість користувачів на сталому навантаженні (за замовчуванням 20)
//   RUN_ID    - префікс імен тестових користувачів (за замовчуванням випадковий)

import http from 'k6/http';
import { check, sleep, fail } from 'k6';

const BASE_URL = (__ENV.BASE_URL || 'http://localhost:8000').replace(/\/$/, '');
const VUS = parseInt(__ENV.VUS || '20', 10);
const RUN_ID = __ENV.RUN_ID || Math.random().toString(36).slice(2, 8);

export const options = {
  scenarios: {
    journey: {
      executor: 'ramping-vus',
      startVUs: 0,
      stages: [
        { duration: '3m', target: VUS }, // наростання від 0 до N
        { duration: '5m', target: VUS }, // стале навантаження
        { duration: '2m', target: 0 },   // спад до нуля
      ],
      gracefulRampDown: '30s',
    },
  },
  thresholds: {
    'http_req_failed{kind:read}': ['rate<0.01'],
    'http_req_failed{kind:write}': ['rate<0.01'],
    'http_req_duration{kind:read}': ['p(95)<1000'],
    'http_req_duration{kind:write}': ['p(95)<1000'],
  },
  summaryTrendStats: ['avg', 'p(50)', 'p(95)', 'p(99)', 'max'],
};

// Перед стартом чекаємо, поки сервіс стане здоровим (до 60 с),
// щоб не засипати його запитами, поки він піднімається.
export function setup() {
  for (let i = 0; i < 30; i++) {
    const r = http.get(`${BASE_URL}/api/health`, {
      tags: { name: 'GET /api/health', kind: 'setup' },
    });
    if (r.status === 200) return;
    sleep(2);
  }
  fail(`service at ${BASE_URL} is not healthy`);
}

// Стан одного віртуального користувача (зберігається між ітераціями).
let token = null;
let myIds = [];

function jsonHeaders() {
  const h = { 'Content-Type': 'application/json' };
  if (token) h.Authorization = `Bearer ${token}`;
  return h;
}

// Реєстрація виконується один раз на користувача: хешування пароля
// (pbkdf2) дороге, тому в кожній ітерації логінитись не варто.
function register() {
  const res = http.post(
    `${BASE_URL}/api/auth/register`,
    JSON.stringify({ username: `lt_${RUN_ID}_${__VU}`, password: 'loadtest-pass' }),
    { headers: jsonHeaders(), tags: { name: 'POST /api/auth/register', kind: 'auth' } },
  );
  if (res.status !== 201) {
    console.error(`register failed: ${res.status} ${res.body}`);
    sleep(2); // пауза, щоб не створювати лавину запитів
    return false;
  }
  token = res.json('access_token');
  return true;
}

function think() {
  sleep(0.2 + Math.random() * 0.4); // пауза 0.2-0.6 с між запитами
}

function read(name, path) {
  const res = http.get(`${BASE_URL}${path}`, {
    headers: jsonHeaders(),
    tags: { name, kind: 'read' },
  });
  check(res, { [`${name} -> 200`]: (r) => r.status === 200 });
  think();
}

export default function () {
  if (!token && !register()) return;

  // --- 1 операція запису ---
  const created = http.post(
    `${BASE_URL}/api/tasks`,
    JSON.stringify({
      title: `task ${__VU}-${__ITER}`,
      description: 'created by load test',
    }),
    { headers: jsonHeaders(), tags: { name: 'POST /api/tasks', kind: 'write' } },
  );
  const ok = check(created, { 'POST /api/tasks -> 201': (r) => r.status === 201 });
  if (!ok) {
    sleep(1);
    return;
  }
  const newId = created.json('id');
  myIds.push(newId);
  think();

  // --- 9 операцій читання ---
  const randomOwnId = () => myIds[Math.floor(Math.random() * myIds.length)];

  read('GET /api/tasks', '/api/tasks');                          // 1. список
  read('GET /api/tasks/{id}', `/api/tasks/${newId}`);            // 2. щойно створена
  read('GET /api/auth/me', '/api/auth/me');                      // 3. дані автора
  read('GET /api/tasks', '/api/tasks');                          // 4. список
  read('GET /api/tasks/{id}', `/api/tasks/${randomOwnId()}`);    // 5. випадкова власна
  read('GET /api/tasks/{id}', `/api/tasks/${newId}`);            // 6. щойно створена
  read('GET /api/tasks', '/api/tasks');                          // 7. список
  read('GET /api/auth/me', '/api/auth/me');                      // 8. дані автора
  read('GET /api/tasks', '/api/tasks');                          // 9. список
}
