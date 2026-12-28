'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import { ArrowRight, MailCheck } from 'lucide-react';
import { AuthFrame, field, useLinkToken } from '@/components/auth-form';
import { Button } from '@/components/common';
import { useForgotPassword, useJoin, useReadInvitation, useResetPassword } from '@/hooks/use-api';

const card = 'card-pop w-full max-w-md rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-7 sm:p-9';
const muted = 'mt-2 text-sm text-[hsl(var(--muted-foreground))]';

function Problem({ children }: { children?: React.ReactNode }) {
  return children ? (
    <div role="alert" className="mt-4 rounded-lg bg-[hsl(var(--destructive)/.1)] px-3 py-2 text-sm text-[hsl(var(--destructive))]">{children}</div>
  ) : null;
}

function BackToSignIn() {
  return <p className="mt-5 text-center text-sm"><Link href="/login" className="font-bold text-[hsl(var(--primary))]">Back to sign in</Link></p>;
}

function NewPassword({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <>
      <label className="mt-4 block text-xs font-bold" htmlFor="new-password">Choose a password</label>
      <input id="new-password" data-testid="input-new-password" type="password" autoComplete="new-password" minLength={8} required value={value}
        onChange={(e) => onChange(e.target.value)} className={field} />
      <p className="mt-1.5 text-[11px] text-[hsl(var(--muted-foreground))]">At least 8 characters.</p>
    </>
  );
}

export function ForgotForm() {
  const forgot = useForgotPassword();
  const [email, setEmail] = useState('');
  return (
    <AuthFrame>
      {forgot.data ? (
        <div className={card} data-testid="panel-forgot-sent">
          <MailCheck size={26} className="text-[hsl(var(--primary))]" />
          <h2 className="mt-3 text-2xl font-bold tracking-[-.04em]">Check your email</h2>
          <p className={muted}>{forgot.data.message} The link works for one hour.</p>
          <BackToSignIn />
        </div>
      ) : (
        <form className={card} onSubmit={(e) => { e.preventDefault(); forgot.mutate({ email }); }}>
          <h2 className="text-2xl font-bold tracking-[-.04em]">Choose a new password</h2>
          <p className={muted}>We send a link to your work email.</p>
          <label className="mt-6 block text-xs font-bold" htmlFor="forgot-email">Work email</label>
          <input id="forgot-email" data-testid="input-forgot-email" type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} className={field} />
          <Problem>{forgot.error?.message}</Problem>
          <Button type="submit" data-testid="button-forgot" disabled={forgot.isPending} className="mt-6 w-full">
            {forgot.isPending ? 'Please wait...' : 'Send the link'} <ArrowRight size={15} />
          </Button>
          <BackToSignIn />
        </form>
      )}
    </AuthFrame>
  );
}

export function ResetForm() {
  const token = useLinkToken();
  const reset = useResetPassword();
  const [password, setPassword] = useState('');
  return (
    <AuthFrame>
      <form className={card} onSubmit={(e) => { e.preventDefault(); reset.mutate({ token: token ?? '', password }, { onSuccess: () => { window.location.href = '/'; } }); }}>
        <h2 className="text-2xl font-bold tracking-[-.04em]">Choose a new password</h2>
        <p className={muted}>Everybody who is signed in to your account, on any device, is signed out.</p>
        <NewPassword value={password} onChange={setPassword} />
        <Problem>{token === '' ? 'This page only works with the link from the email.' : reset.error?.message}</Problem>
        <Button type="submit" data-testid="button-reset" disabled={!token || reset.isPending} className="mt-6 w-full">
          {reset.isPending ? 'Please wait...' : 'Save and sign in'} <ArrowRight size={15} />
        </Button>
        {(token === '' || reset.isError) && (
          <p className="mt-4 text-center text-sm"><Link href="/forgot" className="font-bold text-[hsl(var(--primary))]">Send a new link</Link></p>
        )}
        <BackToSignIn />
      </form>
    </AuthFrame>
  );
}

export function JoinForm() {
  const token = useLinkToken();
  const invitation = useReadInvitation();
  const join = useJoin();
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const { mutate } = invitation;
  useEffect(() => { if (token) mutate(token); }, [token, mutate]);
  const offer = invitation.data;
  return (
    <AuthFrame>
      {offer ? (
        <form className={card} onSubmit={(e) => { e.preventDefault(); join.mutate({ token: token ?? '', name, password }, { onSuccess: () => { window.location.href = '/'; } }); }}>
          <h2 className="break-words text-2xl font-bold tracking-[-.04em]">Join {offer.organization}</h2>
          <p className={muted} data-testid="text-invitation">
            {offer.invitedBy ?? 'An Admin'} invited <strong className="break-all">{offer.email}</strong> as {offer.role} in {offer.team}.
          </p>
          <label className="mt-6 block text-xs font-bold" htmlFor="join-name">Full name</label>
          <input id="join-name" data-testid="input-join-name" autoComplete="name" required minLength={2} value={name} onChange={(e) => setName(e.target.value)} className={field} />
          <NewPassword value={password} onChange={setPassword} />
          <Problem>{join.error?.message}</Problem>
          <Button type="submit" data-testid="button-join" disabled={join.isPending} className="mt-6 w-full">
            {join.isPending ? 'Please wait...' : 'Join'} <ArrowRight size={15} />
          </Button>
        </form>
      ) : (
        <div className={card}>
          <h2 className="text-2xl font-bold tracking-[-.04em]">Your invitation</h2>
          {token === '' || invitation.isError
            ? <Problem>{invitation.error?.message ?? 'This page only works with the link from the email.'}</Problem>
            : <p className={muted}>Loading...</p>}
          <BackToSignIn />
        </div>
      )}
    </AuthFrame>
  );
}
