// Finds the link in the newest email to an address. Emails are text files, written by the API during development
// (apps/api/.outbox), by the built-in API (apps/web/.data/outbox) or by smtp_stub.py. MAIL_OUTBOX names another folder.
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const folders = process.env.MAIL_OUTBOX ? [process.env.MAIL_OUTBOX] : ['apps/api/.outbox', 'apps/web/.data/outbox'].map((f) => path.join(ROOT, f));

export function emailsTo(address) {
  return folders.filter(existsSync)
    .flatMap((folder) => readdirSync(folder).map((name) => ({ name, text: readFileSync(path.join(folder, name), 'utf8') })))
    .filter((e) => e.text.split(/\r?\n/, 1)[0] === `To: ${address}`).sort((a, b) => a.name.localeCompare(b.name)).map((e) => e.text);
}
export function tokenFor(address) {
  const token = emailsTo(address).at(-1)?.match(/\/verify#token=([\w-]+)/)?.[1];
  if (!token) throw new Error(`No confirmation email for ${address} in ${folders.join(' or ')}. Is MAIL_OUTBOX the folder the server uses?`);
  return token;
}
