import { NextResponse } from 'next/server';
import { body, route, setSessionCookie } from '@/lib/auth';
import { sessionInfo } from '@/lib/services';
import { finishSignup } from '@/lib/signup';

export const POST = route(async (req) => {
  const user = finishSignup(await body(req));
  return setSessionCookie(NextResponse.json(sessionInfo(user), { status: 201 }), user.id);
});
