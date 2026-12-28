'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowRight, BrainCircuit, CheckCircle2, MailCheck } from 'lucide-react';
import { Button } from '@/components/common';
import { useAuthOptions, useLogin, useResendConfirmation, useSignup, useVerifyEmail } from '@/hooks/use-api';
import { ThemeToggle } from '@/components/theme';

export const field =
  'mt-2 h-11 w-full rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] px-3 text-sm outline-none focus:ring-2 focus:ring-[hsl(var(--ring)/.3)]';

type Mode = 'login' | 'signup' | 'verify';
const TEXT: Record<Mode, { eyebrow: string; title: string; intro: string; button: string }> = {
  login: { eyebrow: 'Welcome back', title: 'Sign in to BrainBridge', intro: 'Use the email and password for your workspace.', button: 'Sign in' },
  signup: { eyebrow: 'Start your workspace', title: 'Create your organization', intro: 'You will be its Admin. Invite teammates from Administration.', button: 'Create workspace' },
  verify: { eyebrow: 'Almost done', title: 'Confirm your email', intro: 'Enter the password you chose when you signed up. Then your workspace is created.', button: 'Create workspace' },
};

/** What every page has that opens without signing in. */
export function AuthFrame({ children }: { children: React.ReactNode }) {
  return (
    <div className="noise mesh relative grid min-h-[100dvh] bg-[hsl(var(--background))] lg:grid-cols-[1.05fr_1fr]">
      <div className="absolute right-4 top-4 z-10"><ThemeToggle /></div>
      <section className="surface-auth relative hidden flex-col justify-between overflow-hidden p-12 lg:flex" >
        <div className="flex items-center gap-3">
          <div className="gradient-primary grid size-10 place-items-center rounded-xl text-[hsl(var(--primary-foreground))] shadow-[0_10px_24px_-10px_hsl(var(--primary)/.9)]">
            <BrainCircuit size={20} />
          </div>
          <div>
            <div className="text-[15px] font-bold tracking-[-.03em]">BrainBridge</div>
            <div className="font-mono text-[9px] uppercase tracking-[.18em] text-[hsl(var(--muted-foreground))]">Continuity OS</div>
          </div>
        </div>
        <div>
          <h1 className="max-w-md text-5xl font-bold leading-[1.02] tracking-[-.06em]">People leave. Knowledge shouldn&apos;t.</h1>
          <ul className="mt-8 space-y-3 text-sm text-[hsl(var(--muted-foreground))]">
            {[
              'Voice interviews capture what experts know',
              'Reviewers verify before anything becomes trusted',
              'Successors get a handover document and cited answers',
            ].map((x) => (
              <li key={x} className="flex items-center gap-2">
                <CheckCircle2 size={16} className="text-[hsl(var(--primary))]" /> {x}
              </li>
            ))}
          </ul>
        </div>
        <p className="font-mono text-[10px] uppercase tracking-[.14em] text-[hsl(var(--muted-foreground))]">Knowledge continuity for teams</p>
      </section>

      <section className="flex items-center justify-center p-6 sm:p-12">{children}</section>
    </div>
  );
}

/** The secret of an emailed link comes after "#", which browsers never send to a server. It is removed from the address bar too. */
export function useLinkToken(enabled = true) {
  const [token, setToken] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const found = new URLSearchParams(window.location.hash.slice(1)).get('token');
    if (found) window.history.replaceState(null, '', window.location.pathname);
    setToken((current) => found ?? current ?? ''); // React runs this twice in development, the second time without the hash
  }, [enabled]);
  return token;
}

export function AuthForm({ mode }: { mode: Mode }) {
  const login = useLogin();
  const signup = useSignup();
  const verify = useVerifyEmail();
  const resend = useResendConfirmation();
  const [sent, setSent] = useState<{ registration?: string; message: string } | null>(null);
  const [notice, setNotice] = useState('');
  const token = useLinkToken(mode === 'verify') ?? '';
  const options = useAuthOptions().data;
  const [form, setForm] = useState({ name: '', organization: '', email: '', password: '' });
  const [error, setError] = useState('');
  const pending = login.isPending || signup.isPending || verify.isPending;


  const sendAgain = () => {
    setError('');
    setNotice('');
    resend.mutate(sent?.registration ? { registration: sent.registration } : { token }, {
      onSuccess: (r) => { setSent({ registration: r.registration || undefined, message: r.message }); setNotice('Sent again. Only the newest link works.'); },
      onError: (err) => setError(err.message),
    });
  };
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value });

  const done = () => {
    const next = new URLSearchParams(window.location.search).get('next');
    window.location.href = next && next.startsWith('/') && !next.startsWith('//') ? next : '/';
  };

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    if (mode === 'login') login.mutate({ email: form.email, password: form.password }, { onSuccess: done, onError: (err) => setError(err.message) });
    else if (mode === 'verify') verify.mutate({ token, password: form.password }, { onSuccess: done, onError: (err) => setError(err.message) });
    else signup.mutate(form, { onSuccess: setSent, onError: (err) => setError(err.message) });
  };

  return (
    <AuthFrame>
        {sent ? (
          <div data-testid="panel-check-email" className="card-pop w-full max-w-md rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-7 sm:p-9">
            <MailCheck size={26} className="text-[hsl(var(--primary))]" />
            <h2 className="mt-3 text-2xl font-bold tracking-[-.04em]">Check your email</h2>
            <p className="mt-2 text-sm text-[hsl(var(--muted-foreground))]">
              {form.email ? <>We sent a message to <strong className="break-all">{form.email}</strong>.</> : sent.message} Open the link in it to continue. It works for 24 hours.
            </p>
            <p className="mt-3 text-sm text-[hsl(var(--muted-foreground))]">Nothing there? Look in the spam folder, or send it again.</p>
            {process.env.NODE_ENV !== 'production' && (
              <p className="mt-3 text-xs text-[hsl(var(--muted-foreground))]">Development: the email is a text file. The API&apos;s terminal shows where it was saved.</p>
            )}
            {notice && <p role="status" className="mt-4 text-sm font-semibold text-[hsl(var(--primary))]">{notice}</p>}
            {error && <div role="alert" className="mt-4 rounded-lg bg-[hsl(var(--destructive)/.1)] px-3 py-2 text-sm text-[hsl(var(--destructive))]">{error}</div>}
            <Button variant="secondary" data-testid="button-resend" disabled={resend.isPending} onClick={sendAgain} className="mt-6 w-full">
              {resend.isPending ? 'Please wait...' : 'Send it again'}
            </Button>
            <p className="mt-5 text-center text-sm"><Link href="/login" className="font-bold text-[hsl(var(--primary))]">Back to sign in</Link></p>
          </div>
        ) : (
        <form onSubmit={submit} className="card-pop w-full max-w-md rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-7 sm:p-9">
          <div className="font-mono text-[10px] font-bold uppercase tracking-[.16em] text-[hsl(var(--primary))]">
            {TEXT[mode].eyebrow}
          </div>
          <h2 className="mt-3 text-2xl font-bold tracking-[-.04em]">
            {TEXT[mode].title}
          </h2>
          <p className="mt-2 text-sm text-[hsl(var(--muted-foreground))]">
            {TEXT[mode].intro}
          </p>

          {mode === 'signup' && (
            <>
              <label className="mt-6 block text-xs font-bold" htmlFor="auth-name">Full name</label>
              <input id="auth-name" data-testid="input-auth-name" autoComplete="name" value={form.name} onChange={set('name')} className={field} required />
              <label className="mt-4 block text-xs font-bold" htmlFor="auth-org">Organization</label>
              <input id="auth-org" data-testid="input-auth-org" autoComplete="organization" value={form.organization} onChange={set('organization')} className={field} required />
            </>
          )}
          {mode !== 'verify' && (
            <>
              <label className={`${mode === 'login' ? 'mt-6' : 'mt-4'} block text-xs font-bold`} htmlFor="auth-email">Work email</label>
              <input id="auth-email" data-testid="input-auth-email" type="email" autoComplete="email" value={form.email} onChange={set('email')} className={field} required />
            </>
          )}
          <label className="mt-4 block text-xs font-bold" htmlFor="auth-password">Password</label>
          <input
            id="auth-password"
            data-testid="input-auth-password"
            type="password"
            autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
            minLength={mode === 'signup' ? 8 : undefined}
            value={form.password}
            onChange={set('password')}
            className={field}
            required
          />
          {mode === 'login' && options?.email !== false && (
            <p className="mt-2 text-right text-xs"><Link href="/forgot" data-testid="link-forgot" className="font-semibold text-[hsl(var(--primary))]">Forgot your password?</Link></p>
          )}
          {mode === 'signup' && options?.email === false && (
            <p role="status" className="mt-4 text-xs text-[hsl(var(--destructive))]">New workspaces cannot be created here at the moment, because this server cannot send email.</p>
          )}
          {mode === 'signup' && <p className="mt-1.5 text-[11px] text-[hsl(var(--muted-foreground))]">At least 8 characters.</p>}

          {error && (
            <div role="alert" className="mt-4 rounded-lg bg-[hsl(var(--destructive)/.1)] px-3 py-2 text-sm text-[hsl(var(--destructive))]">
              {error}
            </div>
          )}

          <Button type="submit" data-testid="button-auth-submit" disabled={pending} className="mt-6 w-full">
            {pending ? 'Please wait...' : TEXT[mode].button} <ArrowRight size={15} />
          </Button>

          {mode === 'verify' && (
            <Button variant="secondary" type="button" data-testid="button-new-link" disabled={!token || resend.isPending} onClick={sendAgain} className="mt-3 w-full">
              {resend.isPending ? 'Please wait...' : 'Link expired? Send a new one'}
            </Button>
          )}

          <p className="mt-5 text-center text-sm text-[hsl(var(--muted-foreground))]">
            {mode === 'login' ? 'New to BrainBridge? ' : 'Already have an account? '}
            <Link href={mode === 'login' ? '/signup' : '/login'} className="font-bold text-[hsl(var(--primary))]">
              {mode === 'login' ? 'Create an organization' : 'Sign in'}
            </Link>
          </p>
        </form>
        )}
    </AuthFrame>
  );
}
