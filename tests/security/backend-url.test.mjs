// In production every /api request must reach FastAPI. The older built-in API is for `npm run dev` only.
//   node --test tests/security/backend-url.test.mjs            needs only `npm ci` in apps/web
// The last two tests need a running production website and is skipped otherwise. Build and start it with a free port as API:
//   export PROXY_SECRET=$(openssl rand -hex 32) BACKEND_URL=http://127.0.0.1:8099
//   cd apps/web && npx next build && npx next start -p 3099
//   ROUTING_TEST=1 STUB_PORT=8099 BASE_URL=http://127.0.0.1:3099 node --test tests/security/backend-url.test.mjs
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { createServer } from 'node:http';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../apps/web');
const { default: config } = await import(pathToFileURL(path.join(WEB, 'next.config.mjs')).href);
const API_URL = 'https://api.example.com', SECRET = 's'.repeat(32);
const BUILD = 'phase-production-build', START = 'phase-production-server', DEV = 'phase-development-server';

function withEnv(values, fn) {
  const names = ['BACKEND_URL', 'PROXY_SECRET', 'VERCEL', 'BUILTIN_API'];
  const before = names.map((n) => process.env[n]);
  names.forEach((n) => (values[n] === undefined ? delete process.env[n] : (process.env[n] = values[n])));
  try { return fn(); } finally { names.forEach((n, i) => (before[i] === undefined ? delete process.env[n] : (process.env[n] = before[i]))); }
}

test('production refuses a missing or unusable BACKEND_URL', () => {
  for (const phase of [BUILD, START]) {
    for (const value of [undefined, '', '   ']) assert.throws(() => withEnv({ BACKEND_URL: value }, () => config(phase)), /BACKEND_URL is not set/);
    for (const value of ['api.example.com', '/api', 'https://', 'ftp://x']) assert.throws(() => withEnv({ BACKEND_URL: value }, () => config(phase)), /not a web address/);
  }
  assert.throws(() => withEnv({ VERCEL: '1' }, () => config(DEV)), /BACKEND_URL is not set/);
});

test('production refuses a missing or short PROXY_SECRET and does not print it', () => {
  for (const phase of [BUILD, START]) {
    for (const [value, reason] of [[undefined, /not set/], ['', /not set/], [' '.repeat(40), /not set/], ['s'.repeat(31), /too short/]]) {
      assert.throws(() => withEnv({ BACKEND_URL: API_URL, PROXY_SECRET: value }, () => config(phase)),
        (e) => /PROXY_SECRET is/.test(e.message) && reason.test(e.message) && !(value?.trim() && e.message.includes(value)));
    }
  }
  withEnv({ BACKEND_URL: API_URL }, () => config(DEV)); // not needed on a developer's machine
});

test('with BACKEND_URL every /api path goes to it, before any built-in route', async () => {
  for (const phase of [BUILD, START, DEV]) {
    const rules = await withEnv({ BACKEND_URL: `${API_URL}/`, PROXY_SECRET: SECRET }, () => config(phase)).rewrites();
    assert.deepEqual(rules, { beforeFiles: [{ source: '/api/:path*', destination: 'https://api.example.com/api/:path*' }] });
  }
});

test('local development uses the API on this machine, and the older built-in one only when asked', async () => {
  const rules = await withEnv({}, () => config(DEV)).rewrites();
  assert.equal(rules.beforeFiles[0].destination, 'http://127.0.0.1:8000/api/:path*');
  assert.deepEqual(await withEnv({ BUILTIN_API: '1' }, () => config(DEV)).rewrites(), {});
  for (const phase of [BUILD, START]) assert.throws(() => withEnv({ BUILTIN_API: '1' }, () => config(phase)), /BACKEND_URL is not set/);
  assert.throws(() => withEnv({ BUILTIN_API: '1', VERCEL: '1' }, () => config(DEV)), /BACKEND_URL is not set/);
});

for (const [command, missing] of [['build', 'BACKEND_URL'], ['start', 'BACKEND_URL'], ['build', 'PROXY_SECRET'], ['start', 'PROXY_SECRET']]) {
  test(`next ${command} really stops without ${missing}`, () => {
    const env = { ...process.env, NEXT_TELEMETRY_DISABLED: '1', BACKEND_URL: API_URL, PROXY_SECRET: SECRET };
    delete env[missing];
    const nextBin = path.join(WEB, 'node_modules/next/dist/bin/next');
    const res = spawnSync(process.execPath, [nextBin, command, ...(command === 'start' ? ['-p', '0'] : [])], { cwd: WEB, env, encoding: 'utf8', timeout: 60_000 });
    assert.equal(res.error, undefined, 'it ended by itself');
    assert.notEqual(res.status, 0);
    assert.match(res.stdout + res.stderr, new RegExp(`${missing} is not set`));
  });
}

// Every built-in route with each of its methods, found on disk, so a route added later is covered too.
const API = path.join(WEB, 'src/app/api');
const routes = readdirSync(API, { recursive: true }).map((f) => f.split(path.sep).join('/')).filter((f) => f.endsWith('/route.ts')).flatMap((file) => {
  const code = readFileSync(path.join(API, file), 'utf8');
  const url = `/api/${file.replace(/\/route\.ts$/, '').replace(/\[\w+\]/g, 'x1')}`;
  return [...code.matchAll(/export (?:const|async function|function) (GET|POST|PATCH|PUT|DELETE)\b/g)].map((m) => `${m[1]} ${url}`);
});

test('every built-in route refuses to answer in production', () => {
  assert.ok(routes.length >= 30, `found ${routes.length}`);
  assert.match(readFileSync(path.join(WEB, 'src/lib/auth.ts'), 'utf8'), /return async \(req: Request, ctx: C\) => \{\n\s+if \(process\.env\.NODE_ENV === 'production'\) return developmentOnly\(\);/);
  for (const file of readdirSync(API, { recursive: true }).filter((f) => f.endsWith('route.ts'))) {
    const code = readFileSync(path.join(API, file), 'utf8');
    for (const [, handler] of code.matchAll(/export const (?:GET|POST|PATCH|PUT|DELETE) = (\w+)/g)) assert.match(handler, /^(handle|route)$/, file);
    if (/export (?:async )?function/.test(code)) assert.match(code, /NODE_ENV === 'production'\) return developmentOnly\(\)/, file);
  }
});

test('the middleware and the page frame agree on which pages need no sign-in', () => {
  // They once had a list each. The page for confirming an email was missing in one, which sent visitors away from it.
  const read = (f) => readFileSync(path.join(WEB, 'src', f), 'utf8');
  const pages = [...read('lib/public-pages.ts').matchAll(/'(\/\w+)'/g)].map((m) => m[1]);
  assert.deepEqual(pages, ['/login', '/signup', '/verify', '/forgot', '/reset', '/join']);
  for (const page of pages) assert.ok(existsSync(path.join(WEB, 'src/app', page, 'page.tsx')), page);
  for (const f of ['middleware.ts', 'components/layout/Shell.tsx']) assert.match(read(f), /PUBLIC_PAGES\.includes\(/, f);
});

test('no setting is made public', () => {
  const files = readdirSync(path.join(WEB, 'src'), { recursive: true }).filter((f) => /\.(ts|tsx|mjs)$/.test(f));
  for (const f of files) assert.doesNotMatch(readFileSync(path.join(WEB, 'src', f), 'utf8'), /NEXT_PUBLIC_/, f);
});

test('the files sent to browsers contain no secret and no API address', { skip: process.env.ROUTING_TEST ? false : 'set ROUTING_TEST=1 after building, see above' }, () => {
  const folder = path.join(WEB, '.next/static');
  assert.ok(existsSync(folder) && process.env.PROXY_SECRET?.length >= 32, 'build first, with the same PROXY_SECRET as here');
  const files = readdirSync(folder, { recursive: true, withFileTypes: true }).filter((f) => f.isFile());
  assert.ok(files.length > 10);
  for (const f of files) {
    const text = readFileSync(path.join(f.parentPath, f.name), 'utf8');
    for (const private_ of [process.env.PROXY_SECRET, process.env.BACKEND_URL, 'PROXY_SECRET', 'AUTH_SECRET', 'BACKEND_URL']) assert.ok(!text.includes(private_), f.name);
  }
});

test('every /api request to the running website reaches the API', { skip: process.env.ROUTING_TEST ? false : 'set ROUTING_TEST=1 and start the website, see above' }, async () => {
  const seen = [];
  const stub = createServer((req, res) => { seen.push(`${req.method} ${req.url}`); res.setHeader('x-answered-by', 'stub'); res.end('{}'); });
  await new Promise((ok) => stub.listen(Number(process.env.STUB_PORT || 8099), '127.0.0.1', ok));
  try {
    const wanted = [...routes, 'GET /api', 'GET /api/healthz?x=1', 'GET /api/not-a-route', 'POST /api/a/b/c'];
    for (const route of wanted) {
      const [method, url] = route.split(' ');
      const res = await fetch(process.env.BASE_URL + url, { method, body: ['GET', 'DELETE'].includes(method) ? undefined : '{}', redirect: 'manual' });
      assert.equal(res.headers.get('x-answered-by'), 'stub', route);
    }
    assert.deepEqual(seen.map((s) => s.replace(/\/$/, '')), wanted);
  } finally { stub.close(); stub.closeAllConnections(); }
});
