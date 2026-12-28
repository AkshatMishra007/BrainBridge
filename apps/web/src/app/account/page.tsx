'use client';

import React, { useState } from 'react';
import { Badge, Button, LoadingRows, PageHeader } from '@/components/common';
import { inputClass } from '@/components/modal';
import { useChangePassword, useSession } from '@/hooks/use-api';

export default function AccountPage() {
  const session = useSession();
  const change = useChangePassword();
  const [form, setForm] = useState({ current: '', password: '', again: '' });
  const me = session.data?.user;
  const differs = form.again !== '' && form.again !== form.password;
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [key]: e.target.value });

  return (
    <div className="max-w-xl">
      <PageHeader eyebrow="Your account" title="Account" />
      {me ? (
        <div className="card-pop rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-6">
          <div className="flex items-center justify-between gap-3">
            <h2 className="font-bold">{me.name}</h2>
            <Badge tone="teal">{me.role}</Badge>
          </div>
          <p className="mt-1 break-all text-sm text-[hsl(var(--muted-foreground))]">{me.email} · {me.team} · {session.data?.org.name}</p>
          <p className="mt-3 text-xs text-[hsl(var(--muted-foreground))]">An Admin can change your name, team and role.</p>
        </div>
      ) : <LoadingRows count={1} />}

      <form
        className="card-pop mt-5 rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-6"
        onSubmit={(e) => {
          e.preventDefault();
          if (!differs) change.mutate({ current: form.current, password: form.password }, { onSuccess: () => setForm({ current: '', password: '', again: '' }) });
        }}
      >
        <h2 className="font-bold">Change your password</h2>
        <p className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">Your other devices are signed out.</p>
        {([['current', 'Current password', 'current-password'], ['password', 'New password (8 or more characters)', 'new-password'], ['again', 'New password again', 'new-password']] as const).map(
          ([key, label, complete]) => (
            <React.Fragment key={key}>
              <label className="mt-4 block text-xs font-bold" htmlFor={`password-${key}`}>{label}</label>
              <input id={`password-${key}`} data-testid={`input-password-${key}`} type="password" autoComplete={complete} required
                minLength={key === 'current' ? undefined : 8} value={form[key]} onChange={set(key)} className={inputClass} />
            </React.Fragment>
          )
        )}
        {(differs || change.isError) && <p role="alert" className="mt-3 text-sm text-[hsl(var(--destructive))]">{differs ? 'The two new passwords differ.' : change.error?.message}</p>}
        {change.isSuccess && !form.current && <p role="status" className="mt-3 text-sm font-semibold text-[hsl(var(--primary))]">Your password was changed.</p>}
        <Button type="submit" data-testid="button-change-password" className="mt-5" disabled={change.isPending || differs}>{change.isPending ? 'Saving...' : 'Change password'}</Button>
      </form>
    </div>
  );
}
