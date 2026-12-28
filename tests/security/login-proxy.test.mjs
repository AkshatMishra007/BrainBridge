// The hosted path: visitor -> website -> API. Needs both programs running in hosted mode with the same secret of 32 characters or more,
// for example S=$(openssl rand -hex 32):
//   Email:    python tests/security/smtp_stub.py 2525 /tmp/bb-mail
//   API:      VERCEL=1 PROXY_SECRET=$S AUTH_SECRET=$S SMTP_HOST=127.0.0.1 SMTP_PORT=2525 MAIL_FROM=no-reply@bb.example
//             APP_URL=https://bb.example  uvicorn index:app --port 8000
//   Website:  VERCEL=1 PROXY_SECRET=$S BACKEND_URL=http://127.0.0.1:8000  npx next start
//   PROXY_TEST=1 MAIL_OUTBOX=/tmp/bb-mail API_URL=http://localhost:8000 BASE_URL=http://localhost:3000 node --test tests/security/login-proxy.test.mjs
// Here the test writes x-forwarded-for itself, which is what Vercel does for a real visitor.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { emailsTo, tokenFor } from '../mail.mjs';

const BASE = process.env.BASE_URL || 'http://localhost:3000';
const skip = process.env.PROXY_TEST ? false : 'set PROXY_TEST=1 and start both programs in hosted mode';
const run = Math.floor(Math.random() * 250) + 1; // fresh addresses on every run
const login = async (visitor, email, password = 'wrong-password', extra = {}) =>
  (await fetch(`${BASE}/api/auth/login`, {
    method: 'POST', headers: { 'content-type': 'application/json', 'x-forwarded-for': visitor, ...extra }, body: JSON.stringify({ email, password }),
  })).status;

test('visitors are told apart: an attacker is paused, the owner is not', { skip }, async () => {
  const codes = [];
  for (let n = 0; n < 7; n++) codes.push(await login(`203.0.${run}.1`, 'nina@acme.test'));
  assert.deepEqual(codes, [401, 401, 401, 401, 401, 429, 429]);
  assert.equal(await login(`203.0.${run}.2`, 'nina@acme.test', 'BrainBridge@2026'), 200);
});

test('a header made up by the visitor does not give a new address', { skip }, async () => {
  const codes = [];
  for (let n = 0; n < 7; n++) {
    codes.push(await login(`203.0.${run}.3`, 'luis@acme.test', 'wrong-password', { 'x-bb-visitor': `${Math.floor(Date.now() / 1000)}|198.51.100.${n}|${'0'.repeat(64)}`, 'x-real-ip': `198.51.100.${n}` }));
  }
  assert.deepEqual(codes, [401, 401, 401, 401, 401, 429, 429]);
});

test('one visitor trying many accounts is paused', { skip }, async () => {
  const codes = [];
  for (let n = 0; n < 55; n++) codes.push(await login(`203.0.${run}.4`, `person${n}@acme.test`));
  assert.ok(codes.slice(0, 50).every((c) => c === 401));
  assert.ok(codes.slice(50).every((c) => c === 429));
});

test('signing up, confirming and signing out work through the website', { skip }, async () => {
  const email = `hosted-${Date.now()}@mail.test`, visitor = `203.0.${run}.5`;
  const send = (path, body, cookie = '') => fetch(`${BASE}/api/auth/${path}`, {
    method: 'POST', headers: { 'content-type': 'application/json', 'x-forwarded-for': visitor, cookie }, body: JSON.stringify(body),
  });
  const body = { name: 'Hosted Person', email, password: 'longenough1', organization: 'Hosted Test' };
  const started = await send('signup', body);
  assert.equal(started.status, 202);
  const old = tokenFor(email);
  assert.equal((await send('resend', { registration: (await started.json()).registration })).status, 202);
  assert.equal((await send('verify', { token: old, password: body.password })).status, 400, 'replaced by the newer link');
  const done = await send('verify', { token: tokenFor(email), password: body.password });
  assert.equal(done.status, 201);
  const cookies = done.headers.getSetCookie();
  for (const c of cookies) assert.match(c, /HttpOnly/i), assert.match(c, /Secure/i), assert.match(c, /SameSite=lax/i), assert.doesNotMatch(c, /Domain=/i);
  const cookie = cookies.find((c) => c.startsWith('bb_session=')).split(';')[0];
  const session = async () => (await fetch(`${BASE}/api/session`, { headers: { cookie } })).status;
  assert.equal(await session(), 200);
  assert.equal((await send('logout', {}, cookie)).status, 200);
  assert.equal(await session(), 401, 'the copied cookie is of no use');
  assert.equal((await send('signup', body)).status, 202);
  assert.match(emailsTo(email).at(-1), /already have an account/);
});

test('the API cannot be used directly to sign in or sign up', { skip: skip || !process.env.API_URL ? skip || 'set API_URL' : false }, async () => {
  for (const path of ['login', 'signup', 'resend']) {
    const res = await fetch(`${process.env.API_URL}/api/auth/${path}`, {
      method: 'POST', headers: { 'content-type': 'application/json', 'x-forwarded-for': '198.51.100.1' },
      body: JSON.stringify({ name: 'Direct', email: 'nina@acme.test', password: 'BrainBridge@2026', organization: 'Direct' }),
    });
    assert.equal(res.status, 403, path);
  }
});
