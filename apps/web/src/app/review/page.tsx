'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import {
  ArrowRight,
  Check,
  CheckCircle2,
  Clock3,
  RefreshCw,
  Sparkles,
  X,
} from 'lucide-react';
import {
  Badge,
  Button,
  LoadingRows,
  PageHeader,
  QueryMessage,
} from '@/components/common';
import { useKnowledgePage, useListKnowledge, useReviewKnowledge, useSession, useUnhelpfulAnswers } from '@/hooks/use-api';

export default function ReviewPage() {
  const query = useListKnowledge({ status: 'Review' });
  const items = query.data ?? [];
  const router = useRouter();
  const [decisions, setDecisions] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState('');
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState({ title: '', description: '', steps: '', exceptions: '' });
  const review = useReviewKnowledge();
  const session = useSession();
  const me = session.data?.user;
  const canReview = !!me && ['Reviewer', 'Manager', 'Admin'].includes(me.role);
  const overdue = useKnowledgePage({ overdue: true, limit: 50, offset: 0 }).data?.items ?? [];
  const unhelpful = useUnhelpfulAnswers(canReview).data ?? [];
  const requireNote = !!session.data?.settings?.requireReviewNote;
  const pending = items.filter((item) => !decisions[item.id]).length;

  // The server decides; this only explains it in advance.
  const isMine = (item: { ownerId: string; authorId?: string | null }) => !!me && [item.ownerId, item.authorId].includes(me.id);

  const decide = (id: string, decision: string, label: string) =>
    review.mutate(
      { id, decision, note: notes[id] },
      {
        onSuccess: (item) => {
          setDecisions((current) => ({ ...current, [id]: label }));
          setNotice(`"${item.title}" is now ${item.status}. The decision was recorded in the audit log.`);
        },
        onError: (e) => setNotice(e.message),
      }
    );

  const saveEdit = (id: string) =>
    review.mutate(
      {
        id,
        decision: 'edit',
        title: draft.title,
        description: draft.description,
        steps: draft.steps.split('\n').map((x) => x.trim()).filter(Boolean),
        exceptions: draft.exceptions.split('\n').map((x) => x.trim()).filter(Boolean),
      },
      {
        onSuccess: (item) => {
          setEditing(null);
          setNotice(`Saved version ${item.versions.length} of "${item.title}".`);
        },
        onError: (e) => setNotice(e.message),
      }
    );

  return (
    <div>
      <PageHeader
        eyebrow="Human-in-the-loop"
        title="Review the signal."
        description="Interviews and colleagues provide the drafts. People decide what becomes trusted organizational memory."
        action={
          <div className="flex items-center gap-2">
            <Badge tone="gold">
              <Clock3 size={12} /> {pending} awaiting review
            </Badge>
          </div>
        }
      />

      {notice && (
        <div className="mb-5 flex items-center justify-between rounded-lg bg-[hsl(var(--primary)/.1)] px-4 py-3 text-sm text-[hsl(var(--primary))]">
          <span>{notice}</span>
          <button
            aria-label="Dismiss notice"
            data-testid="button-dismiss-notice"
            onClick={() => setNotice('')}
          >
            <X size={15} />
          </button>
        </div>
      )}

      {query.isLoading ? (
        <LoadingRows count={4} />
      ) : query.isError ? (
        <QueryMessage error onRetry={() => query.refetch()} />
      ) : items.length ? (
        <div className="space-y-4">
          {items.map((item) => (
            <article
              key={item.id}
              data-testid={`card-review-${item.id}`}
              className="card-pop card-hover rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-5 sm:p-6"
            >
              <div className="flex flex-col justify-between gap-4 sm:flex-row">
                <div className="flex gap-4">
                  <div className="grid size-10 shrink-0 place-items-center rounded-xl bg-[hsl(var(--accent)/.2)] text-[hsl(35_48%_32%)] dark:text-[hsl(40_90%_68%)]">
                    <Sparkles size={19} />
                  </div>
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="gold">{item.sourceInterviewId ? 'From an interview' : 'Written by hand'}</Badge>
                      {item.confidentiality === 'Restricted' && <Badge tone="violet">Restricted</Badge>}
                      <span className="text-xs text-[hsl(var(--muted-foreground))]">
                        {item.area} · {item.type} · {item.owner}
                      </span>
                    </div>
                    <h2 className="mt-2 text-lg font-bold">{item.title}</h2>
                    <p className="mt-2 max-w-3xl text-sm leading-6 text-[hsl(var(--muted-foreground))]">
                      {item.description}
                    </p>
                  </div>
                </div>
                <div className="shrink-0 text-left sm:text-right">
                  <div className="font-mono text-2xl font-bold text-[hsl(var(--primary))]">
                    {item.coverage}%
                  </div>
                  <div className="text-[10px] uppercase tracking-wide text-[hsl(var(--muted-foreground))]">
                    context coverage
                  </div>
                </div>
              </div>

              {(item.steps.length > 0 || item.exceptions.length > 0 || item.gaps.length > 0) && editing !== item.id && (
                <div className="mt-4 grid gap-3 text-sm sm:grid-cols-3">
                  {([['Steps', item.steps], ['Exceptions', item.exceptions], ['Gaps detected', item.gaps]] as [string, string[]][]).map(([label, list]) => (
                    <div key={label} className="rounded-xl bg-[hsl(var(--muted)/.6)] p-3">
                      <div className="font-mono text-[10px] uppercase tracking-[.14em] text-[hsl(var(--muted-foreground))]">{label}</div>
                      {list.length ? (
                        <ul className="mt-1 list-disc space-y-1 pl-4 text-xs leading-5">
                          {list.map((x) => <li key={x}>{x}</li>)}
                        </ul>
                      ) : (
                        <div className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">None</div>
                      )}
                    </div>
                  ))}
                </div>
              )}

              {editing === item.id && (
                <div className="mt-4 space-y-3 text-sm">
                  <input
                    aria-label="Title"
                    value={draft.title}
                    onChange={(e) => setDraft({ ...draft, title: e.target.value })}
                    className="h-10 w-full rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] px-3"
                  />
                  <textarea
                    aria-label="Description"
                    value={draft.description}
                    onChange={(e) => setDraft({ ...draft, description: e.target.value })}
                    className="min-h-20 w-full rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] p-3"
                  />
                  <div className="grid gap-3 sm:grid-cols-2">
                    <textarea
                      aria-label="Steps, one per line"
                      placeholder="Steps, one per line"
                      value={draft.steps}
                      onChange={(e) => setDraft({ ...draft, steps: e.target.value })}
                      className="min-h-28 w-full rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] p-3"
                    />
                    <textarea
                      aria-label="Exceptions, one per line"
                      placeholder="Exceptions, one per line"
                      value={draft.exceptions}
                      onChange={(e) => setDraft({ ...draft, exceptions: e.target.value })}
                      className="min-h-28 w-full rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] p-3"
                    />
                  </div>
                  <div className="flex gap-2">
                    <Button disabled={review.isPending} onClick={() => saveEdit(item.id)}>Save edits</Button>
                    <Button variant="ghost" onClick={() => setEditing(null)}>Cancel</Button>
                  </div>
                </div>
              )}

              {decisions[item.id] ? (
                <div className="mt-5 flex items-center gap-2 rounded-lg bg-[hsl(var(--primary)/.1)] px-3 py-2 text-sm font-semibold text-[hsl(var(--primary))]">
                  <CheckCircle2 size={16} /> {decisions[item.id]} and recorded
                </div>
              ) : (
                <div className="mt-5 flex flex-wrap gap-2 border-t border-[hsl(var(--border))] pt-4">
                  {item.reviewNote && (
                    <div data-testid={`text-review-note-${item.id}`} className="w-full rounded-lg bg-[hsl(var(--muted))] px-3 py-2 text-xs">
                      <span className="font-mono text-[10px] uppercase tracking-[.14em] text-[hsl(var(--muted-foreground))]">Reviewer note</span>
                      <div className="mt-1 text-[hsl(var(--foreground))]">{item.reviewNote}</div>
                    </div>
                  )}
                  {!canReview || isMine(item) ? (
                    <div className="w-full text-xs text-[hsl(var(--muted-foreground))]">
                      {isMine(item)
                        ? 'You own or wrote this item, so another reviewer must verify it. You can still edit it.'
                        : `Your role (${me?.role ?? '...'}) can read the queue, but only Reviewers, Managers and Admins can decide.`}
                    </div>
                  ) : (
                    <input
                      aria-label={requireNote ? 'Note (required to reject or request changes)' : 'Review note'}
                      data-testid={`input-review-note-${item.id}`}
                      placeholder={requireNote ? 'Note (required to reject or request changes)' : 'Optional note for the author'}
                      value={notes[item.id] ?? ''}
                      onChange={(e) => setNotes({ ...notes, [item.id]: e.target.value })}
                      className="h-10 w-full rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] px-3 text-sm"
                    />
                  )}
                  <Button
                    data-testid={`button-approve-${item.id}`}
                    disabled={review.isPending || !canReview || isMine(item)}
                    onClick={() => decide(item.id, 'approve', 'Approved')}
                  >
                    <Check size={15} /> Approve for verification
                  </Button>
                  <Button
                    variant="secondary"
                    data-testid={`button-request-changes-${item.id}`}
                    disabled={review.isPending || !canReview || isMine(item) || (requireNote && !(notes[item.id] ?? '').trim())}
                    onClick={() => decide(item.id, 'request_changes', 'Changes requested')}
                  >
                    <RefreshCw size={15} /> Request changes
                  </Button>
                  <Button
                    variant="ghost"
                    data-testid={`button-reject-${item.id}`}
                    disabled={review.isPending || !canReview || isMine(item) || (requireNote && !(notes[item.id] ?? '').trim())}
                    onClick={() => decide(item.id, 'reject', 'Rejected')}
                  >
                    Reject
                  </Button>
                  <Button
                    variant="ghost"
                    data-testid={`button-edit-${item.id}`}
                    disabled={!canReview && item.ownerId !== me?.id}
                    onClick={() => {
                      setEditing(item.id);
                      setDraft({
                        title: item.title,
                        description: item.description,
                        steps: item.steps.join('\n'),
                        exceptions: item.exceptions.join('\n'),
                      });
                    }}
                  >
                    Edit
                  </Button>
                  <Button
                    variant="ghost"
                    className="ml-auto"
                    data-testid={`button-review-details-${item.id}`}
                    onClick={() => router.push(`/knowledge/${item.id}`)}
                  >
                    View provenance <ArrowRight size={14} />
                  </Button>
                </div>
              )}
            </article>
          ))}
          <Link
            href="/knowledge"
            className="inline-flex items-center gap-1 text-xs font-bold text-[hsl(var(--primary))]"
          >
            Browse the full repository <ArrowRight size={13} />
          </Link>
        </div>
      ) : (
        <QueryMessage label="No items in the review queue." />
      )}

      {overdue.length > 0 && (
        <section className="mt-8" data-testid="section-overdue">
          <h2 className="font-bold">Due to be checked again</h2>
          <p className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">Verified before, but the review date has passed. Open an item to confirm it or change it.</p>
          <ul className="mt-3 divide-y divide-[hsl(var(--border))] rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))]">
            {overdue.map((k) => (
              <li key={k.id}>
                <Link href={`/knowledge/${k.id}`} className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 text-sm hover:bg-[hsl(var(--muted)/.5)]">
                  <span className="font-semibold">{k.title}</span>
                  <span className="text-xs text-[hsl(var(--muted-foreground))]">{k.owner} · was due {k.reviewDate}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      {canReview && unhelpful.length > 0 && (
        <section className="mt-8" data-testid="section-unhelpful">
          <h2 className="font-bold">Answers that did not help</h2>
          <p className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">Questions to the assistant that colleagues marked. They show which knowledge is missing or wrong.</p>
          <ul className="mt-3 divide-y divide-[hsl(var(--border))] rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))]">
            {unhelpful.map((m) => (
              <li key={m.id} className="px-5 py-3 text-sm">
                <div className="font-semibold">{m.question}</div>
                {m.note && <div className="mt-1">{m.note}</div>}
                <div className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">{m.askedBy} · {m.time} · {m.sources.length ? m.sources.join(', ') : 'no source found'}</div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
