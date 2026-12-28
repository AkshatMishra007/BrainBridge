import { NextResponse, type NextRequest } from 'next/server';
import { PUBLIC_PAGES } from '@/lib/public-pages';

const LIMITED = ['/api/auth/login', '/api/auth/signup', '/api/auth/resend', '/api/auth/forgot'];
const VISITOR_HEADER = 'x-bb-visitor';

/**
 * Tells the API who is signing in or up, for its limits. The API sees only this site's address, so the visitor's travels
 * in a header signed with PROXY_SECRET (the same value in both projects). In production the API refuses these requests
 * without it. A copy sent by the visitor is always removed. The random number lets the API accept each header only once.
 */
async function withVisitorAddress(req: NextRequest) {
  const headers = new Headers(req.headers);
  headers.delete(VISITOR_HEADER);
  const secret = process.env.PROXY_SECRET ?? '';
  const forwarded = req.headers.get('x-forwarded-for')?.split(',').map((x) => x.trim()) ?? [];
  // Vercel writes this header itself. Elsewhere the reverse proxy in front of this site adds the true address at the end.
  const address = process.env.VERCEL ? forwarded[0] : forwarded.at(-1);
  if (secret.trim().length >= 32 && address) {
    const payload = `${Math.floor(Date.now() / 1000)}|${address}|${crypto.randomUUID()}`;
    const bytes = new TextEncoder();
    const key = await crypto.subtle.importKey('raw', bytes.encode(secret), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
    const mac = new Uint8Array(await crypto.subtle.sign('HMAC', key, bytes.encode(`${req.method} ${req.nextUrl.pathname}|${payload}`)));
    headers.set(VISITOR_HEADER, `${payload}|${Array.from(mac, (b) => b.toString(16).padStart(2, '0')).join('')}`);
  } else if (process.env.NODE_ENV === 'production') {
    console.error(`[BrainBridge] ${address ? 'PROXY_SECRET is missing or too short' : 'The address of the visitor is missing'}: nobody can sign in.`);
    return NextResponse.json({ error: 'The server is not set up correctly. Its log names the setting to change.' }, { status: 503 });
  }
  return NextResponse.next({ request: { headers } });
}

/** Pages require a session cookie; the API verifies its signature and returns 401 otherwise. */
export async function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;
  if (LIMITED.includes(pathname)) return withVisitorAddress(req);
  const hasSession = Boolean(req.cookies.get('bb_session')?.value);
  if (PUBLIC_PAGES.includes(pathname)) return NextResponse.next();
  if (!hasSession) {
    const url = new URL('/login', req.url);
    if (pathname !== '/') url.searchParams.set('next', pathname);
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ['/api/auth/login', '/api/auth/signup', '/api/auth/resend', '/api/auth/forgot', '/((?!api|_next|favicon\\.ico|.*\\..*).*)'],
};
