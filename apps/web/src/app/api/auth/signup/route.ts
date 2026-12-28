import { NextResponse } from 'next/server';
import { body, route } from '@/lib/auth';
import { startSignup } from '@/lib/signup';

// `next dev` only, like every built-in route (see developmentOnly in lib/auth.ts).
export const POST = route(async (req) => NextResponse.json(startSignup(await body(req)), { status: 202 }));
