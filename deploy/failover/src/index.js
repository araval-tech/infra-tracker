// Automatic failover for kaamchaluhai.in (docs/deploy-server.md, "Failover to Cloudflare Pages").
//
// The site is served by our own server through a Cloudflare Tunnel. When that server or its internet connection is
// down, this Worker points kaamchaluhai.in and www back to the Cloudflare Pages copy (which the deploy workflow keeps
// current while the repository variable HOSTING is "both"), and points them back to the tunnel once the server has
// been healthy for a while. It runs every minute (cron trigger), has no route and answers no requests.
//
// Health: GET CHECK_URL (the tunnel-only test host's /_release.txt) must answer 200 with a release name; up to
// ATTEMPTS tries, a few seconds apart, within one run. A run that finds the server unhealthy only marks the records
// "suspect"; failover happens when it is still unhealthy FAIL_MINUTES after the first suspect run. Failing back waits
// until the server has been healthy and the failover is at least BACK_MINUTES old.
//
// State lives in the DNS records' own comment field, so nothing is written while all is well:
//   "kch-failover: suspect since <ISO time>"      the server failed a run; still on the server
//   "kch-failover: on pages since <ISO time>"     failed over by this Worker
// Records pointing at Pages WITHOUT our comment were moved by hand: this Worker leaves them alone. MODE=off stops it.
//
// Secret CF_DNS_TOKEN: a token that can edit DNS records of the zone and nothing else.

const MARK = 'kch-failover:';
const SUSPECT = `${MARK} suspect since `;
const ON_PAGES = `${MARK} on pages since `;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function api(env, path, init = {}) {
  const res = await fetch(`https://api.cloudflare.com/client/v4/zones/${env.ZONE_ID}${path}`, {
    ...init,
    headers: {Authorization: `Bearer ${env.CF_DNS_TOKEN}`, 'Content-Type': 'application/json'},
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok || !body.success) throw new Error(`DNS API ${init.method || 'GET'} ${path}: ${res.status} ${JSON.stringify(body.errors || [])}`);
  return body.result;
}

async function records(env) {
  const hosts = env.HOSTS.split(',').map((h) => h.trim()).filter(Boolean);
  const out = [];
  for (const name of hosts) {
    const found = await api(env, `/dns_records?type=CNAME&name=${encodeURIComponent(name)}`);
    if (found.length !== 1) throw new Error(`expected one CNAME record for ${name}, found ${found.length}`);
    out.push(found[0]);
  }
  return out;
}

const patch = (env, rec, fields) => api(env, `/dns_records/${rec.id}`, {method: 'PATCH', body: JSON.stringify(fields)});

export async function healthy(env, fetcher = fetch, wait = sleep) {
  const attempts = Number(env.ATTEMPTS || 3);
  for (let i = 0; i < attempts; i++) {
    try {
      const res = await fetcher(`${env.CHECK_URL}?failover-check=${Date.now()}`, {
        headers: {'User-Agent': 'kaam-chalu-hai-failover (+https://github.com/araval-tech/infra-tracker)', 'Cache-Control': 'no-cache'},
        signal: AbortSignal.timeout(10000),
      });
      const text = res.ok ? (await res.text()).trim() : '';
      if (res.status === 200 && /^\d{8}T\d{6}Z-[0-9a-f]{7,}/.test(text)) return true;
      console.log(`check ${i + 1}/${attempts}: ${res.status}`);
    } catch (e) {
      console.log(`check ${i + 1}/${attempts}: ${e.message}`);
    }
    if (i + 1 < attempts) await wait(Number(env.ATTEMPT_GAP_MS || 8000));
  }
  return false;
}

const since = (comment, prefix) => {
  const t = Date.parse((comment || '').slice(prefix.length));
  return Number.isFinite(t) ? t : null;
};

// One run: returns what it did, for the log and the tests.
export async function run(env, {now = Date.now(), check = () => healthy(env), recs = () => records(env), write = (r, f) => patch(env, r, f)} = {}) {
  if ((env.MODE || 'auto') !== 'auto') return 'off';
  const list = await recs();
  const tunnel = env.TUNNEL_TARGET.toLowerCase();
  const pages = env.PAGES_TARGET.toLowerCase();
  const target = (r) => r.content.toLowerCase().replace(/\.$/, '');
  const onTunnel = list.every((r) => target(r) === tunnel);
  const onPages = list.every((r) => target(r) === pages);
  const comment = list[0].comment || '';
  const iso = new Date(now).toISOString();

  if (onTunnel) {
    const ok = await check();
    if (ok) {
      if (list.some((r) => (r.comment || '').startsWith(MARK))) {
        for (const r of list) await write(r, {comment: ''});
        return 'healthy again (cleared suspect)';
      }
      return 'healthy';
    }
    const t = since(comment, SUSPECT);
    if (t === null) {
      for (const r of list) await write(r, {comment: SUSPECT + iso});
      return 'suspect';
    }
    if (now - t < Number(env.FAIL_MINUTES || 3) * 60000) return 'still suspect';
    for (const r of list) await write(r, {content: env.PAGES_TARGET, proxied: true, comment: ON_PAGES + iso});
    return 'FAILED OVER to pages';
  }

  if (onPages) {
    const t = since(comment, ON_PAGES);
    if (t === null) return 'on pages by hand (left alone)';
    if (now - t < Number(env.BACK_MINUTES || 10) * 60000) return 'on pages, waiting';
    if (!(await check())) return 'on pages, server still down';
    for (const r of list) await write(r, {content: env.TUNNEL_TARGET, proxied: true, comment: ''});
    return 'BACK on the server';
  }

  return 'records disagree (left alone): ' + list.map((r) => `${r.name}->${target(r)}`).join(', ');
}

export default {
  async scheduled(event, env, ctx) {
    try {
      console.log(`failover: ${await run(env)}`);
    } catch (e) {
      console.log(`failover error: ${e.message}`);
      throw e;
    }
  },
};
