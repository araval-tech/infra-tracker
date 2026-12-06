// node --test deploy/worker/test/api.test.mjs: the Worker's /api handlers (app/functions/api/hit.js and tellus.js,
// the same code the Pages Functions run) against an in-memory SQLite built from app/migrations/, in place of D1.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readdirSync, readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {DatabaseSync} from 'node:sqlite';
import worker from '../src/index.js';
import {SECTIONS} from '../../../app/functions/api/hit.js';

const ROOT = fileURLToPath(new URL('../../../', import.meta.url));
const SITE = 'https://kaamchaluhai.in';
const IP = '203.0.113.7';

// the part of the D1 binding the handlers use: prepare().bind().run(), batch()
function fakeD1() {
  const db = new DatabaseSync(':memory:');
  const dir = ROOT + 'app/migrations/';
  for (const f of readdirSync(dir).filter((f) => f.endsWith('.sql')).sort()) db.exec(readFileSync(dir + f, 'utf8'));
  const stmt = (sql, args = []) => ({
    bind: (...a) => stmt(sql, a),
    run: async () => ({success: true, results: db.prepare(sql).all(...args), meta: {}}),
  });
  return {
    db,
    prepare: (sql) => stmt(sql),
    async batch(list) {
      db.exec('BEGIN');
      try {
        const out = [];
        for (const s of list) out.push(await s.run());
        db.exec('COMMIT');
        return out;
      } catch (e) {
        db.exec('ROLLBACK');
        throw e;
      }
    },
  };
}

const setup = () => {
  const REPORTS = fakeD1();
  return {env: {REPORTS, RATE_SALT_KEY: 'test-salt-key'}, rows: (sql) => REPORTS.db.prepare(sql).all().map((r) => ({...r}))};
};
const post = (path, body, {origin = SITE, ctype = 'application/json', ip = IP, method = 'POST'} = {}) => {
  const headers = {'CF-Connecting-IP': ip};
  if (origin) headers.Origin = origin;
  if (ctype) headers['Content-Type'] = ctype;
  return new Request(SITE + path, {method, headers, ...(method === 'GET' ? {} : {body: typeof body === 'string' ? body : JSON.stringify(body)})});
};
const hit = (env, body, opts) => worker.fetch(post('/api/hit', body, opts), env);
const today = () => new Date().toISOString().slice(0, 10);

test('a hit is counted per day, tag and page; the section comes from the path, the language prefix stays', async () => {
  const {env, rows} = setup();
  for (const [via, path] of [['wa', '/p/nhai-x/'], ['wa', '/p/nhai-x/'], ['link', '/p/nhai-x/'], ['wa', '/hi/c/delhi-mumbai/'], ['wa', '/'], ['link', '/hi/'], ['wa', '/tenders/mh']]) {
    const r = await hit(env, {via, path});
    assert.equal(r.status, 204, `${via} ${path}`);
    assert.equal(await r.text(), '');
    assert.equal(r.headers.get('Cache-Control'), 'no-store');
  }
  assert.deepEqual(rows('SELECT day, via, section, path, n FROM share_hits ORDER BY path, via'), [
    {day: today(), via: 'wa', section: 'home', path: '/', n: 1},
    {day: today(), via: 'link', section: 'home', path: '/hi/', n: 1},
    {day: today(), via: 'wa', section: 'c', path: '/hi/c/delhi-mumbai/', n: 1},
    {day: today(), via: 'link', section: 'p', path: '/p/nhai-x/', n: 1},
    {day: today(), via: 'wa', section: 'p', path: '/p/nhai-x/', n: 2},
    {day: today(), via: 'wa', section: 'tenders', path: '/tenders/mh/', n: 1},
  ]);
});

test('nothing about the visitor is stored: the counter has no such column, the rate key is a salted hash', async () => {
  const {env, rows} = setup();
  assert.equal((await hit(env, {via: 'wa', path: '/r/rail-x/'})).status, 204);
  assert.deepEqual(rows('SELECT name FROM pragma_table_info(\'share_hits\') ORDER BY cid').map((r) => r.name), ['day', 'via', 'section', 'path', 'n']);
  const keys = rows('SELECT k FROM rate_hits').map((r) => r.k);
  assert.equal(keys.length, 1);
  assert.match(keys[0], /^hit:[0-9a-f]{64}:\d+$/);
  assert.ok(!keys[0].includes(IP));
});

test('bad requests are refused and count nothing', async () => {
  const {env, rows} = setup();
  const cases = [
    [{via: 'wa', path: '/p/x/'}, {method: 'GET'}, 405, 'method'],
    [{via: 'wa', path: '/p/x/'}, {origin: 'https://evil.example'}, 403, 'origin'],
    [{via: 'wa', path: '/p/x/'}, {origin: null}, 403, 'origin'],
    [{via: 'wa', path: '/p/x/'}, {ctype: 'text/plain'}, 415, 'content-type'],
    ['{"via":', {}, 400, 'body'],
    [[1, 2], {}, 400, 'body'],
    [{via: 'wa', path: '/p/x/', id: 'abc'}, {}, 400, 'fields'],
    [{via: 'wa'}, {}, 400, 'fields'],
    [{via: 'fb', path: '/p/x/'}, {}, 400, 'via'],
    [{via: ['wa'], path: '/p/x/'}, {}, 400, 'via'],
    ...['p/x/', '//evil.example/', '/p/../x/', '/p//x/', '/p/x/?via=wa', '/p/x y/', '/og/x.png', '/unknown/', '/hi/hi/', '/' + 'a'.repeat(250), 42].map(
      (path) => [{via: 'wa', path}, {}, 400, 'path'],
    ),
    [{via: 'wa', path: '/p/' + 'x'.repeat(600) + '/'}, {}, 413, 'size'],
  ];
  // the rate limit comes first (as in Tell-us): one address per case keeps it out of the way
  for (const [i, [body, opts, status, error]] of cases.entries()) {
    const r = await hit(env, body, {ip: `192.0.2.${i + 1}`, ...opts});
    assert.equal(r.status, status, JSON.stringify([body, opts]));
    assert.deepEqual(await r.json(), {ok: false, error});
  }
  assert.deepEqual(rows('SELECT * FROM share_hits'), []);
  const r = await hit({REPORTS: env.REPORTS}, {via: 'wa', path: '/p/x/'});
  assert.equal(r.status, 503);
});

test('10 hits a minute per client, on a counter of its own: Tell-us from the same address still works', async () => {
  const {env, rows} = setup();
  for (let i = 0; i < 10; i++) assert.equal((await hit(env, {via: 'wa', path: '/p/x/'})).status, 204);
  const over = await hit(env, {via: 'wa', path: '/p/x/'});
  assert.equal(over.status, 429);
  assert.equal(over.headers.get('Retry-After'), '60');
  assert.equal((await hit(env, {via: 'wa', path: '/p/x/'}, {ip: '198.51.100.9'})).status, 204);
  assert.equal(rows('SELECT n FROM share_hits')[0].n, 11);
  const report = {page_id: 'nhai-x', page_url: '/p/nhai-x/', kind: 'open', since: null, link: null, text: '', data_date: '2026-12-01'};
  const r = await worker.fetch(post('/api/tellus', report), env);
  assert.equal(r.status, 201);
  assert.equal(rows('SELECT COUNT(*) AS c FROM reports')[0].c, 1);
});

test('anything else under /api/ is a 404', async () => {
  const {env} = setup();
  const r = await worker.fetch(post('/api/hits', {via: 'wa', path: '/p/x/'}), env);
  assert.equal(r.status, 404);
});

test('every top-level route of the site is a section /api/hit accepts', () => {
  const routes = readdirSync(ROOT + 'app/src/app/(en)', {withFileTypes: true}).filter((d) => d.isDirectory()).map((d) => d.name).sort();
  assert.deepEqual([...SECTIONS].sort(), routes);
});
