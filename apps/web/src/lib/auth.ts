import crypto from 'node:crypto';
import { cookies } from 'next/headers';
import { NextResponse } from 'next/server';
import { db, discardLocal, flush, syncIn, type Role, type User } from './store';

export const SESSION_COOKIE = 'bb_session';
const SESSION_DAYS = 7;

class ConfigurationError extends Error {}

/** Same rule as _secret() in apps/api/app/security.py: production refuses a missing or short secret. */
function secret() {
  const own = process.env.AUTH_SECRET;
  const blob = process.env.BLOB_READ_WRITE_TOKEN;
  const value = own || blob || '';
  const production = Boolean(process.env.VERCEL || blob) || process.env.NODE_ENV === 'production';
  if (production && value.trim().length < 32) {
    throw new ConfigurationError(
      `${own || !blob ? 'AUTH_SECRET' : 'BLOB_READ_WRITE_TOKEN'} is ${value ? 'too short' : 'not set'}. Set AUTH_SECRET to a random value of at least 32 characters (for example: openssl rand -hex 32) and restart.`
    );
  }
  if (own) return own;
  // Older deployments without AUTH_SECRET: derived from the server-only Blob token, so their sessions stay valid.
  if (blob) return crypto.createHash('sha256').update(`bb-session:${blob}`).digest('hex');
  return 'brainbridge-local-dev-secret'; // public, only for `next dev` on a developer's own machine
}

export { hashPassword, verifyPassword } from './password';

// ---------------------------------------------------------------- sessions

const sign = (payload: string) => crypto.createHmac('sha256', secret()).update(payload).digest('base64url');

export function createSessionToken(userId: string) {
  const payload = `${userId}.${Date.now() + SESSION_DAYS * 86_400_000}`;
  return `${payload}.${sign(payload)}`;
}

export function readSessionToken(token?: string | null): string | null {
  if (!token) return null;
  const parts = token.split('.');
  if (parts.length !== 3) return null;
  const [userId, exp, sig] = parts;
  const expected = sign(`${userId}.${exp}`);
  if (sig.length !== expected.length || !crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(expected))) return null;
  if (Number(exp) < Date.now()) return null;
  return userId;
}

export function setSessionCookie(res: NextResponse, userId: string) {
  res.cookies.set(SESSION_COOKIE, createSessionToken(userId), {
    httpOnly: true,
    sameSite: 'lax',
    secure: process.env.NODE_ENV === 'production',
    path: '/',
    maxAge: SESSION_DAYS * 86_400,
  });
  return res;
}

export function clearSessionCookie(res: NextResponse) {
  res.cookies.set(SESSION_COOKIE, '', { httpOnly: true, path: '/', maxAge: 0 });
  return res;
}

/**
 * Resolves the signed-in user. The org is always derived from that user on
 * the server, so a client cannot choose a tenant.
 */
export async function currentUser(): Promise<User> {
  const jar = await cookies();
  const id = readSessionToken(jar.get(SESSION_COOKIE)?.value);
  const user = id ? db().users.find((u) => u.id === id) : undefined;
  if (!user) throw new HttpError(401, 'Please sign in.');
  return user;
}

export class HttpError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export function requireRole(user: User, roles: Role[], action: string) {
  if (!roles.includes(user.role)) {
    throw new HttpError(403, `${user.role} role cannot ${action}. Requires: ${roles.join(', ')}.`);
  }
}

function errorResponse(err: unknown) {
  if (err instanceof HttpError) return NextResponse.json({ error: err.message }, { status: err.status });
  if (err instanceof SyntaxError) return NextResponse.json({ error: 'Invalid request body.' }, { status: 400 });
  if (err instanceof ConfigurationError) {
    console.error('[BrainBridge]', err.message);
    return NextResponse.json({ error: 'The server is not set up correctly. Its log names the setting to change.' }, { status: 503 });
  }
  console.error('[BrainBridge]', err);
  return NextResponse.json({ error: 'Something went wrong on the server. Please try again.' }, { status: 500 });
}

/**
 * The built-in API is for `next dev` only. next.config.mjs already refuses a production build without BACKEND_URL and
 * sends every /api request to FastAPI, so this answers only if that is ever changed or bypassed.
 */
export function developmentOnly() {
  console.error('[BrainBridge] A request reached the built-in API in production. Set BACKEND_URL and build again.');
  return NextResponse.json({ error: 'The server is not set up correctly. Its log names the setting to change.' }, { status: 503 });
}

/**
 * Wraps a route handler: loads shared state, runs the handler, saves changes.
 * If another server instance saved first, it reloads and retries.
 */
export function route<C = unknown>(
  fn: (req: Request, ctx: C) => Promise<unknown> | unknown
) {
  return async (req: Request, ctx: C) => {
    if (process.env.NODE_ENV === 'production') return developmentOnly();
    const raw = req.method === 'GET' || req.method === 'HEAD' ? '' : await req.text();
    for (let attempt = 0; attempt < 10; attempt++) {
      // Back off with jitter when another instance saved at the same moment.
      if (attempt) await new Promise((r) => setTimeout(r, 40 + Math.random() * 120 * attempt));
      try {
        await syncIn();
        const clone = new Request(req.url, { method: req.method, headers: req.headers, body: raw || undefined });
        const result = await fn(clone, ctx);
        if (!(await flush())) continue; // conflict: retry on fresh state
        if (result instanceof Response) return result;
        return NextResponse.json(result ?? { ok: true }, { status: req.method === 'POST' ? 201 : 200 });
      } catch (err) {
        discardLocal();
        return errorResponse(err);
      }
    }
    return NextResponse.json({ error: 'The server was busy. Please try again.' }, { status: 503 });
  };
}

/** Authenticated route: resolves the user first. */
export function handle<C = unknown>(fn: (req: Request, user: User, ctx: C) => Promise<unknown> | unknown) {
  return route<C>(async (req, ctx) => fn(req, await currentUser(), ctx));
}

export async function body<T = Record<string, unknown>>(req: Request): Promise<T> {
  const text = await req.text();
  return (text ? JSON.parse(text) : {}) as T;
}
