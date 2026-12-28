import { NextResponse } from 'next/server';
import { clearSessionCookie, developmentOnly } from '@/lib/auth';

export async function POST() {
  if (process.env.NODE_ENV === 'production') return developmentOnly();
  return clearSessionCookie(NextResponse.json({ ok: true }));
}
