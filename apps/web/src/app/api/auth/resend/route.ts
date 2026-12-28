import { NextResponse } from 'next/server';
import { body, route } from '@/lib/auth';
import { resendLink } from '@/lib/signup';

export const POST = route(async (req) => NextResponse.json(resendLink(await body(req)), { status: 202 }));
