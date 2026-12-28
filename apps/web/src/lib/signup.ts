/**
 * Sign-up of the built-in development API: the same steps and answers as apps/api/app/routers/signup.py, without limits.
 * It never sends email. Each message is saved as a text file, so that the link can be opened from there.
 */
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { HttpError } from './auth';
import { hashPassword, verifyPassword } from './password';
import { createWorkspace, validateAccount } from './services';
import { db, mutate } from './store';

const DAY = 86_400_000;
const random = (bytes: number) => crypto.randomBytes(bytes).toString('base64url');
const hash = (token: string) => crypto.createHash('sha256').update(token).digest('hex');

function saveEmail(to: string, subject: string, text: string) {
  const folder = process.env.MAIL_OUTBOX || path.join(process.cwd(), '.data', 'outbox');
  fs.mkdirSync(folder, { recursive: true });
  const file = path.join(folder, `${Date.now()}000000-${random(3)}.txt`);
  fs.writeFileSync(file, `To: ${to}\nSubject: ${subject}\n\n${text}`);
  console.warn(`[BrainBridge] Development only: an email was saved to ${file} instead of being sent.`);
}

function sendLink(id: string) {
  const token = random(32);
  const email = mutate((store) => {
    const p = store.pendingSignups!.find((x) => x.id === id)!;
    const taken = store.users.some((u) => u.email.toLowerCase() === p.email);
    p.tokenHash = taken ? null : hash(token);
    p.expiresAt = Date.now() + DAY;
    return { to: p.email, taken };
  });
  const site = (process.env.APP_URL || 'http://localhost:3000').replace(/\/+$/, '');
  if (email.taken) saveEmail(email.to, 'Your BrainBridge account', `You already have an account. Sign in here:\n\n${site}/login\n`);
  else saveEmail(email.to, 'Confirm your email for BrainBridge', `Open this link within 24 hours and enter the password you chose:\n\n${site}/verify#token=${token}\n`);
}

const accepted = (registration: string) => ({ registration, message: 'Check your email. We sent a message that tells you how to continue.' });

export function startSignup(input: { name?: string; email?: string; password?: string; organization?: string }) {
  const { name, email, password } = validateAccount(input);
  const organization = String(input.organization ?? '').trim();
  if (organization.length < 2) throw new HttpError(422, 'Enter your organization name.');
  const id = random(16);
  mutate((store) => {
    store.pendingSignups = (store.pendingSignups ?? []).filter((p) => p.expiresAt > Date.now() - 7 * DAY);
    store.pendingSignups.push({ id, email, name, organization, passwordHash: hashPassword(password), tokenHash: null, expiresAt: Date.now() });
  });
  sendLink(id);
  return accepted(id);
}

export function resendLink(input: { registration?: string; token?: string }) {
  const p = (db().pendingSignups ?? []).find((x) => x.id === input.registration || (input.token && x.tokenHash === hash(String(input.token))));
  if (p) sendLink(p.id);
  return accepted(String(input.registration ?? ''));
}

export function finishSignup(input: { token?: string; password?: string }) {
  const tokenHash = hash(String(input.token ?? ''));
  const p = (db().pendingSignups ?? []).find((x) => x.tokenHash === tokenHash && x.expiresAt > Date.now());
  if (!p) throw new HttpError(400, 'This link does not work any more. Links can be used once and expire after 24 hours.');
  if (!verifyPassword(String(input.password ?? ''), p.passwordHash)) throw new HttpError(401, 'That is not the password you chose when you signed up.');
  return createWorkspace(p);
}
