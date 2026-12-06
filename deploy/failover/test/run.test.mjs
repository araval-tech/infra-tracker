// node --test deploy/failover/test: the failover decisions, with fake DNS records and a fake health check.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {run, healthy} from '../src/index.js';

const env = {
  MODE: 'auto', HOSTS: 'kaamchaluhai.in,www.kaamchaluhai.in', ZONE_ID: 'z',
  TUNNEL_TARGET: 'abc.cfargotunnel.com', PAGES_TARGET: 'kaam-chalu-hai.pages.dev',
  CHECK_URL: 'https://origin-test.example/_release.txt', FAIL_MINUTES: '3', BACK_MINUTES: '10',
};
const T0 = Date.parse('2026-12-06T05:00:00Z');
const min = (n) => n * 60000;
const recs = (content, comment = '') => [
  {id: '1', name: 'kaamchaluhai.in', content, comment},
  {id: '2', name: 'www.kaamchaluhai.in', content, comment},
];
function harness(list, ok) {
  const writes = [];
  return {
    writes,
    deps: (now) => ({now, check: async () => ok, recs: async () => list, write: async (r, f) => { writes.push([r.name, f]); Object.assign(r, f); }}),
  };
}

test('healthy on the tunnel: nothing written', async () => {
  const h = harness(recs(env.TUNNEL_TARGET), true);
  assert.equal(await run(env, h.deps(T0)), 'healthy');
  assert.equal(h.writes.length, 0);
});

test('a failed run only marks suspect; failover after FAIL_MINUTES; back after BACK_MINUTES and healthy', async () => {
  const list = recs(env.TUNNEL_TARGET);
  let h = harness(list, false);
  assert.equal(await run(env, h.deps(T0)), 'suspect');
  assert.match(list[0].comment, /^kch-failover: suspect since 2026-12-06T05:00:00/);
  assert.equal(await run(env, h.deps(T0 + min(2))), 'still suspect');
  assert.equal(await run(env, h.deps(T0 + min(3))), 'FAILED OVER to pages');
  assert.deepEqual(list.map((r) => r.content), [env.PAGES_TARGET, env.PAGES_TARGET]);
  assert.match(list[1].comment, /^kch-failover: on pages since /);
  assert.equal(await run(env, h.deps(T0 + min(8))), 'on pages, waiting');
  assert.equal(await run(env, h.deps(T0 + min(14))), 'on pages, server still down');
  h = harness(list, true);
  assert.equal(await run(env, h.deps(T0 + min(15))), 'BACK on the server');
  assert.deepEqual(list.map((r) => [r.content, r.comment]), [[env.TUNNEL_TARGET, ''], [env.TUNNEL_TARGET, '']]);
});

test('a blip that recovers clears the suspect mark and does not fail over', async () => {
  const list = recs(env.TUNNEL_TARGET);
  await run(env, harness(list, false).deps(T0));
  const h = harness(list, true);
  assert.equal(await run(env, h.deps(T0 + min(1))), 'healthy again (cleared suspect)');
  assert.equal(list[0].comment, '');
  assert.equal(list[0].content, env.TUNNEL_TARGET);
});

test('records moved to Pages by hand are left alone, even when the server is healthy', async () => {
  const h = harness(recs(env.PAGES_TARGET, ''), true);
  assert.equal(await run(env, h.deps(T0 + min(60))), 'on pages by hand (left alone)');
  assert.equal(h.writes.length, 0);
});

test('records that disagree are left alone; MODE=off does nothing', async () => {
  const list = [{id: '1', name: 'kaamchaluhai.in', content: env.TUNNEL_TARGET}, {id: '2', name: 'www.kaamchaluhai.in', content: env.PAGES_TARGET}];
  assert.match(await run(env, harness(list, false).deps(T0)), /^records disagree/);
  assert.equal(await run({...env, MODE: 'off'}, harness(recs(env.TUNNEL_TARGET), false).deps(T0)), 'off');
});

test('health: a release name passes; a 404 page, a 530 and errors fail', async () => {
  const e = {...env, ATTEMPTS: '2'};
  const nowait = async () => {};
  const respond = (status, body) => async () => new Response(body, {status});
  assert.equal(await healthy(e, respond(200, '20261206T042046Z-ab1a4fe\nbuilt …'), nowait), true);
  assert.equal(await healthy(e, respond(200, '<!DOCTYPE html>'), nowait), false);
  assert.equal(await healthy(e, respond(530, 'error 1033'), nowait), false);
  assert.equal(await healthy(e, async () => { throw new Error('timeout'); }, nowait), false);
  let n = 0;
  assert.equal(await healthy(e, async () => (++n === 1 ? new Response('', {status: 502}) : new Response('20261206T042046Z-ab1a4fe', {status: 200})), nowait), true);
});
