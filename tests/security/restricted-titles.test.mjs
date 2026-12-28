// Restricted titles must not reach people who may not open the item. Runs over HTTP against a running server, so the same
// checks cover both backends: FastAPI (BACKEND_URL set) and the older TypeScript routes (BACKEND_URL not set).
//   BASE_URL=http://localhost:3000 node --test tests/security/restricted-titles.test.mjs
// The suite resets the demo data. k-9 "Payroll export credentials rotation" is Restricted and owned by Maya.
import { test } from 'node:test';
import assert from 'node:assert/strict';

const BASE = process.env.BASE_URL || 'http://localhost:3000';
const cookies = new Map();
async function call(who, method, path, body) {
  if (!cookies.has(who)) {
    const res = await fetch(`${BASE}/api/auth/login`, {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ email: `${who}@acme.test`, password: 'BrainBridge@2026' }),
    });
    assert.equal(res.status, 200, `login ${who}`);
    cookies.set(who, res.headers.get('set-cookie').split(';')[0]);
  }
  const res = await fetch(BASE + path, {
    method, headers: { cookie: cookies.get(who), ...(body ? { 'content-type': 'application/json' } : {}) }, body: body && JSON.stringify(body),
  });
  const text = await res.text();
  return { status: res.status, text, data: text.startsWith('{') || text.startsWith('[') ? JSON.parse(text) : null };
}
const OUTSIDERS = ['samira', 'theo', 'helen'];
const INSIDERS = ['maya', 'marcus', 'dana', 'priya'];
const reset = () => call('priya', 'POST', '/api/admin/reset');
const decide = async (decision, extra = {}) => assert.equal((await call('marcus', 'PATCH', '/api/knowledge/k-9', { decision, ...extra })).status, 200, decision);
const feed = async (who) => (await call(who, 'GET', '/api/activity')).data;

const EVENTS = {
  'Knowledge edited': () => decide('edit', { title: 'Payroll export credentials v2' }),
  'Knowledge archived': () => decide('archive'),
  'Knowledge restored': async () => { await decide('archive'); await decide('restore'); },
  'Submitted for review': async () => { await decide('mark_outdated'); await decide('submit'); },
  'Marked outdated': () => decide('mark_outdated'),
  'Knowledge approved': async () => { await decide('mark_outdated'); await decide('approve'); },
  'Knowledge rejected': async () => { await decide('mark_outdated'); await decide('reject', { note: 'Payroll vault is wrong' }); },
  'Changes requested': async () => { await decide('mark_outdated'); await decide('request_changes'); },
  'Document uploaded': () => call('maya', 'POST', '/api/documents', { name: 'Payroll.txt', text: 'Payroll vault notes', knowledgeId: 'k-9' }),
  'Evidence linked': async () => {
    const d = (await call('theo', 'POST', '/api/documents', { name: 'Payroll.txt', text: 'Payroll vault notes' })).data;
    await call('dana', 'PATCH', `/api/documents/${d.id}`, { link: 'k-9' });
  },
  'Document deleted': async () => {
    const d = (await call('maya', 'POST', '/api/documents', { name: 'Payroll.txt', text: 'Payroll vault notes', knowledgeId: 'k-9' })).data;
    await call('dana', 'DELETE', `/api/documents/${d.id}`);
  },
  'Assistant query': () => call('maya', 'POST', '/api/assistant/ask', { question: 'How do Payroll export credentials rotate?' }),
  'Transfer task completed': async () => {
    const t = (await call('dana', 'POST', '/api/transfers', { title: 'Backup', ownerId: 'u-maya', successorId: 'u-samira', area: 'Finance operations' })).data;
    const task = t.tasks.find((x) => x.title.includes('Payroll'));
    await call('dana', 'PATCH', `/api/transfers/${t.id}/tasks/${task.id}`, { status: 'Completed' });
  },
};

for (const [action, run] of Object.entries(EVENTS)) {
  test(`activity feed: ${action}`, async () => {
    await reset();
    await run();
    const event = (await feed('marcus')).find((e) => e.title === action);
    assert.match(event.detail, /payroll/i);
    const isRestricted = action !== 'Assistant query'; // that one names a person, so only the question is hidden
    for (const who of OUTSIDERS) {
      const events = await feed(who);
      if (action !== 'Document deleted') assert.equal(events.some((e) => e.id === event.id), !isRestricted, who);
      assert.doesNotMatch(JSON.stringify(events), /payroll|restricted/i, who);
    }
  });
}

test('transfer tasks', async () => {
  await reset();
  const t = (await call('dana', 'POST', '/api/transfers', { title: 'Backup', ownerId: 'u-maya', successorId: 'u-samira', area: 'Finance operations' })).data;
  for (const who of [...OUTSIDERS, ...INSIDERS]) {
    const mine = (await call(who, 'GET', '/api/transfers')).data.find((x) => x.id === t.id);
    assert.equal(mine.tasks.length, t.tasks.length - (INSIDERS.includes(who) ? 0 : 1), 'the Restricted task is left out');
    assert.equal(mine.taskCount, mine.tasks.length);
    assert.ok(mine.tasks.some((x) => x.title === 'Study and explain "Payment reconciliation workflow"'));
    assert.equal(/payroll/i.test(JSON.stringify(mine)), INSIDERS.includes(who), who);
  }
});

test('documents, items, assistant and all other pages', async () => {
  await reset();
  const d = (await call('theo', 'POST', '/api/documents', { name: 'Payroll.txt', text: 'Payroll vault notes about payment reconciliation workflow' })).data;
  await call('dana', 'PATCH', `/api/documents/${d.id}`, { link: 'k-1' });
  assert.match((await call('theo', 'GET', `/api/documents/${d.id}`)).text, /vault notes/);
  await call('dana', 'PATCH', `/api/documents/${d.id}`, { link: 'k-9' });
  const statuses = ['All', 'Draft', 'Review', 'Verified', 'Outdated', 'Archived', 'Rejected'].map((s) => `/api/knowledge?status=${s}`);
  for (const who of OUTSIDERS) {
    assert.equal((await call(who, 'GET', `/api/documents/${d.id}`)).status, 404);
    assert.equal((await call(who, 'GET', '/api/knowledge/k-9')).status, 404);
    for (const path of ['/api/documents', '/api/knowledge', '/api/knowledge/k-1', '/api/transfers', '/api/risks', '/api/dashboard/summary', '/api/activity', '/api/interviews', '/api/org', ...statuses]) {
      const res = await call(who, 'GET', path);
      assert.equal(res.status, 200, path);
      assert.doesNotMatch(res.text, /payroll/i, `${who} ${path}`);
    }
    for (const question of ['payroll export credentials rotation', 'How does the payment reconciliation workflow work?']) {
      const { answer, sources, citations } = (await call(who, 'POST', '/api/assistant/ask', { question })).data;
      assert.doesNotMatch(JSON.stringify({ answer, sources, citations }), /payroll/i, `${who} ${question}`);
    }
  }
  assert.match((await call('marcus', 'GET', '/api/knowledge/k-1')).text, /Payroll\.txt/);
  await reset();
});

test('a workspace with a hidden item looks the same as one without it', async () => {
  const see = async () => {
    const out = {};
    for (const who of OUTSIDERS) {
      for (const path of ['/api/knowledge?status=Outdated', '/api/risks', '/api/dashboard/summary', '/api/org', '/api/users', '/api/knowledge', '/api/transfers', '/api/activity', '/api/documents']) {
        out[`${who} ${path}`] = JSON.parse(JSON.stringify((await call(who, 'GET', path)).data, (key, v) => (key === 'id' || key === 'time' || key === 'updatedAt' ? undefined : v)));
      }
    }
    return out;
  };
  await reset();
  const before = await see();
  await decide('mark_outdated');
  await decide('edit', { title: 'Payroll export credentials v2' });
  await call('maya', 'POST', '/api/documents', { name: 'Payroll.txt', text: 'Payroll vault notes', knowledgeId: 'k-9' });
  assert.deepEqual(await see(), before);
});

test('evidence is changed only by the owner of the item or a reviewing role', async () => {
  await reset();
  const d = (await call('theo', 'POST', '/api/documents', { name: 'notes.txt', text: 'Month end notes' })).data;
  const patch = (who, body) => call(who, 'PATCH', `/api/documents/${d.id}`, body);
  for (const who of [...OUTSIDERS]) {
    assert.equal((await patch(who, { link: 'k-1' })).status, 403, `${who} link`);
    assert.equal((await call(who, 'POST', '/api/documents', { name: 'x.txt', text: 'x', knowledgeId: 'k-1' })).status, 403, `${who} upload`);
    assert.equal((await patch(who, { unlink: 'k-9' })).status, 404, `${who} hidden item`);
  }
  assert.equal((await patch('maya', { link: 'k-9' })).status, 403, 'would hide a colleague\'s file');
  for (const who of INSIDERS) {
    assert.equal((await patch(who, { link: 'k-1' })).data.linkedItems, 1, `${who} link`);
    for (const other of OUTSIDERS) assert.equal((await patch(other, { unlink: 'k-1' })).status, 403, `${other} unlink`);
    assert.equal((await call('theo', 'DELETE', `/api/documents/${d.id}`)).status, 403, 'the uploader cannot remove evidence by deleting it');
    assert.equal((await patch(who, { unlink: 'k-1' })).data.linkedItems, 0, `${who} unlink`);
  }
  assert.equal((await call('theo', 'DELETE', `/api/documents/${d.id}`)).status, 200);
  await reset();
});

test('the successor finishes the visible tasks without learning that others are open', async () => {
  await reset();
  const t = (await call('dana', 'POST', '/api/transfers', { title: 'Backup', ownerId: 'u-maya', successorId: 'u-samira', area: 'Finance operations' })).data;
  const hidden = t.tasks.filter((x) => x.hiddenFromSuccessor);
  assert.equal(hidden.length, 1);
  const task = (who, id) => call(who, 'PATCH', `/api/transfers/${t.id}/tasks/${id}`, { status: 'Completed' });
  assert.equal((await task('samira', hidden[0].id)).status, 404);
  let mine;
  for (const x of t.tasks) if (!x.hiddenFromSuccessor) mine = (await task('samira', x.id)).data;
  assert.deepEqual([mine.status, mine.progress], ['Ready for verification', 100]);
  assert.doesNotMatch(JSON.stringify(mine), /hiddenFromSuccessor/);
  assert.equal((await call('marcus', 'POST', `/api/transfers/${t.id}/verify`, { note: 'ok' })).status, 409);
  assert.equal((await task('maya', hidden[0].id)).data.status, 'Ready for verification');
  assert.equal((await call('marcus', 'POST', `/api/transfers/${t.id}/verify`, { note: 'ok' })).status, 201);
  await reset();
});
