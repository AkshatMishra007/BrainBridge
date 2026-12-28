'use client';

import React, { useState } from 'react';
import { Button } from '@/components/common';
import { inputClass, textClass } from '@/components/modal';
import { useListAreas, useListUsers, useSession, type KnowledgeInput, type KnowledgeItem } from '@/hooks/use-api';
import { knowledgeTypes } from '@/lib/workflow';

const REVIEWERS = ['Reviewer', 'Manager', 'Admin'];
const lines = (text: string) => text.split('\n').map((x) => x.trim()).filter(Boolean);
const label = 'mt-4 block text-xs font-bold';
const hint = 'font-normal text-[hsl(var(--muted-foreground))]';

/** Suggests the areas in use and accepts a new one. */
export function AreaInput({ id, value, onChange, testId }: { id: string; value: string; onChange: (value: string) => void; testId: string }) {
  const areas = useListAreas();
  return (
    <>
      <input id={id} data-testid={testId} list={`${id}-list`} maxLength={80} required value={value} onChange={(e) => onChange(e.target.value)}
        placeholder="Choose one or type a new one" className={inputClass} />
      <datalist id={`${id}-list`}>{(areas.data ?? []).map((a) => <option key={a} value={a} />)}</datalist>
    </>
  );
}

/** Writes a new item, or edits one when `item` is given. */
export function KnowledgeForm({ item, pending, error, onSave, onCancel }: {
  item?: KnowledgeItem; pending: boolean; error?: string; onSave: (data: KnowledgeInput, submit: boolean) => void; onCancel: () => void;
}) {
  const users = useListUsers();
  const me = useSession().data?.user;
  const [form, setForm] = useState({
    title: item?.title ?? '', type: item?.type ?? 'Workflow', area: item?.area ?? '', description: item?.description ?? '',
    steps: (item?.steps ?? []).join('\n'), exceptions: (item?.exceptions ?? []).join('\n'), contacts: (item?.contacts ?? []).join('\n'),
    gaps: (item?.gaps ?? []).join('\n'), confidentiality: item?.confidentiality ?? 'Internal', ownerId: item?.ownerId ?? '',
  });
  const isReviewer = !!me && REVIEWERS.includes(me.role);
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>) => setForm({ ...form, [key]: e.target.value });
  const save = (submit: boolean) => onSave({
    title: form.title.trim(), type: form.type, area: form.area.trim(), description: form.description.trim(),
    steps: lines(form.steps), exceptions: lines(form.exceptions), contacts: lines(form.contacts), confidentiality: form.confidentiality,
    ...(item ? { gaps: lines(form.gaps) } : {}), ...(form.ownerId ? { ownerId: form.ownerId } : {}),
  }, submit);
  const types = Array.from(new Set([...knowledgeTypes, form.type]));

  return (
    <form onSubmit={(e) => { e.preventDefault(); save(false); }}>
      <label className={label} htmlFor="k-title">Title</label>
      <input id="k-title" data-testid="input-knowledge-title" required minLength={3} maxLength={200} value={form.title} onChange={set('title')} className={inputClass} />
      <div className="grid gap-x-4 sm:grid-cols-2">
        <div>
          <label className={label} htmlFor="k-area">Knowledge area</label>
          <AreaInput id="k-area" testId="input-knowledge-area" value={form.area} onChange={(area) => setForm({ ...form, area })} />
        </div>
        <div>
          <label className={label} htmlFor="k-type">Type</label>
          <select id="k-type" data-testid="select-type" value={form.type} onChange={set('type')} className={inputClass}>{types.map((t) => <option key={t}>{t}</option>)}</select>
        </div>
      </div>
      <label className={label} htmlFor="k-description">Description <span className={hint}>(what it is for and when it matters)</span></label>
      <textarea id="k-description" data-testid="input-knowledge-description" required minLength={20} maxLength={5000} value={form.description} onChange={set('description')} className={textClass} />
      <div className="grid gap-x-4 sm:grid-cols-2">
        {([['steps', 'Steps'], ['exceptions', 'Exceptions'], ['contacts', 'People to contact'], ...(item ? [['gaps', 'Open gaps'] as const] : [])] as const).map(([key, name]) => (
          <div key={key}>
            <label className={label} htmlFor={`k-${key}`}>{name} <span className={hint}>(one per line)</span></label>
            <textarea id={`k-${key}`} data-testid={`input-knowledge-${key}`} value={form[key]} onChange={set(key)} className={textClass} />
          </div>
        ))}
        <div>
          <label className={label} htmlFor="k-access">Who may see it</label>
          <select id="k-access" data-testid="select-confidentiality" value={form.confidentiality} onChange={set('confidentiality')}
            disabled={!isReviewer && item?.confidentiality === 'Restricted'} className={inputClass}>
            <option value="Internal">Internal: everybody in the workspace</option>
            <option value="Restricted">Restricted: owner, Reviewers, Managers, Admins</option>
          </select>
        </div>
        {isReviewer && (
          <div>
            <label className={label} htmlFor="k-owner">Owner</label>
            <select id="k-owner" data-testid="select-owner" value={form.ownerId} onChange={set('ownerId')} className={inputClass}>
              {!item?.ownerId && <option value="">{item ? 'Unassigned' : 'Me'}</option>}
              {(users.data ?? []).filter((u) => u.active !== false || u.id === item?.ownerId).map((u) => <option key={u.id} value={u.id}>{u.name} · {u.team}</option>)}
            </select>
          </div>
        )}
      </div>
      {item?.status === 'Verified' && (
        <p className="mt-4 text-xs text-[hsl(var(--muted-foreground))]">Changes to the title, text, steps, exceptions or contacts send this item back to review.</p>
      )}
      {error && <p role="alert" data-testid="text-form-error" className="mt-4 rounded-lg bg-[hsl(var(--destructive)/.08)] p-3 text-sm text-[hsl(var(--destructive))]">{error}</p>}
      <div className="mt-6 flex flex-wrap justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onCancel}>Cancel</Button>
        <Button type="submit" variant={item ? 'primary' : 'secondary'} data-testid="button-save-knowledge" disabled={pending}>{pending ? 'Saving...' : item ? 'Save' : 'Save as draft'}</Button>
        {!item && (
          <Button type="button" data-testid="button-save-submit-knowledge" disabled={pending}
            onClick={(e) => { if (e.currentTarget.form?.reportValidity()) save(true); }}>Save and send to review</Button>
        )}
      </div>
    </form>
  );
}
