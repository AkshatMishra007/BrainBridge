'use client';

import React, { useMemo, useState } from 'react';
import Link from 'next/link';
import {
  Link2,
  MessageSquareText,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react';
import {
  Badge,
  Button,
  PageHeader,
} from '@/components/common';
import {
  useAnswerFeedback, useAskAssistant, useAssistantHistory, useClearHistory, useListKnowledge, type SavedAnswer,
} from '@/hooks/use-api';

function Feedback({ item }: { item: SavedAnswer }) {
  const send = useAnswerFeedback();
  const [note, setNote] = useState<string | null>(null);
  if (!item.id || item.confidence === 'Withdrawn') return null;
  const style = (on: boolean) => `rounded-lg p-1.5 ${on ? 'text-[hsl(var(--primary))]' : 'text-[hsl(var(--muted-foreground))]'} hover:bg-[hsl(var(--card))]`;
  return (
    <div className="mt-4 flex flex-wrap items-center gap-2 text-xs text-[hsl(var(--muted-foreground))]">
      Was this helpful?
      <button aria-label="Helpful" aria-pressed={item.feedback === 'helpful'} data-testid="button-helpful" disabled={send.isPending} className={style(item.feedback === 'helpful')}
        onClick={() => { setNote(null); send.mutate({ id: item.id, value: item.feedback === 'helpful' ? null : 'helpful' }); }}><ThumbsUp size={14} /></button>
      <button aria-label="Not helpful" aria-pressed={item.feedback === 'not_helpful'} data-testid="button-not-helpful" disabled={send.isPending} className={style(item.feedback === 'not_helpful')}
        onClick={() => { if (item.feedback === 'not_helpful') send.mutate({ id: item.id, value: null }); else { setNote(''); send.mutate({ id: item.id, value: 'not_helpful' }); } }}><ThumbsDown size={14} /></button>
      {note !== null && (
        <form className="flex min-w-0 flex-1 gap-2" onSubmit={(e) => { e.preventDefault(); send.mutate({ id: item.id, value: 'not_helpful', note }, { onSuccess: () => setNote(null) }); }}>
          <input aria-label="What was missing?" data-testid="input-feedback-note" placeholder="What was missing or wrong?" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)}
            className="h-8 min-w-0 flex-1 rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] px-2" />
          <Button type="submit" variant="secondary" className="px-3 py-1 text-xs" disabled={!note.trim() || send.isPending}>Send</Button>
        </form>
      )}
      {send.isError && <span role="alert" className="text-[hsl(var(--destructive))]">{send.error.message}</span>}
    </div>
  );
}

export default function AssistantPage() {
  const ask = useAskAssistant();
  const [question, setQuestion] = useState('');
  const [error, setError] = useState('');
  const history = useAssistantHistory();
  const clear = useClearHistory();
  const [fresh, setFresh] = useState<SavedAnswer[]>([]);
  // The server's copy wins, because it checks again what this person may see.
  const saved = history.data ?? [];
  const thread = [...saved, ...fresh.filter((m) => !saved.some((x) => x.id === m.id))].reverse();

  const verified = useListKnowledge({ status: 'Verified' });
  const suggestions = useMemo(
    () =>
      (verified.data ?? []).slice(0, 4).map((item, i) =>
        [`How does ${item.title} work?`, `Who owns ${item.title}?`, `What are the exceptions in ${item.title}?`, `Walk me through ${item.title}.`][i % 4]
      ),
    [verified.data]
  );

  const submit = (override?: string) => {
    const asked = (override ?? question).trim();
    if (!asked || ask.isPending) return;
    setQuestion(asked);
    ask.mutate(
      { data: { question: asked } },
      {
        onSuccess: (result) => {
          setFresh((current) => [...current, { ...result, id: result.id ?? '', question: asked, feedback: null, time: 'just now', sourcesChanged: false }]);
          void history.refetch();
          setQuestion('');
          setError('');
        },
        onError: (e) => setError(e.message),
      }
    );
  };

  return (
    <div>
      <PageHeader
        eyebrow="Evidence-grounded answers"
        title="Ask the organization."
        description="BrainBridge answers from approved knowledge first, marks anything taken from an uploaded document as unverified, and shows its sources."
      />

      <div className="grid gap-6 xl:grid-cols-[1fr_340px]">
        <section className="card-pop rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-5 sm:p-8">
          <div className="flex items-center gap-3">
            <div className="gradient-primary grid size-11 place-items-center rounded-xl text-[hsl(var(--primary-foreground))] shadow-[0_12px_26px_-12px_hsl(var(--primary)/.9)]">
              <Sparkles size={20} />
            </div>
            <div>
              <h2 className="font-bold">Grounded assistant</h2>
              <p className="text-xs text-[hsl(var(--muted-foreground))]">
                Approved knowledge first. Uploaded documents are marked as unverified.
              </p>
            </div>
          </div>

          {error && <div className="mt-6 rounded-lg bg-[hsl(var(--destructive)/.1)] px-4 py-3 text-sm text-[hsl(var(--destructive))]">{error}</div>}
          {history.isError && <p role="alert" className="mt-6 text-sm text-[hsl(var(--destructive))]">Your earlier answers could not be loaded.</p>}
          {thread.length ? (
            <div className="mt-8 space-y-4">
              {thread.map((item, threadIndex) => (
                <div key={item.id} data-testid="card-answer" className="rounded-xl bg-[hsl(var(--muted)/.7)] p-5">
                  <div className="flex justify-between gap-3 text-xs font-semibold text-[hsl(var(--muted-foreground))]"><span>{item.question}</span><span className="shrink-0 font-normal">{item.time}</span></div>
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-[10px] font-bold uppercase tracking-[.14em] text-[hsl(var(--primary))]">
                      Answer
                    </span>
                    <Badge tone={item.citations.some((c) => c.kind !== 'document') ? 'teal' : 'gold'}>
                      <ShieldCheck size={12} /> {item.confidence}
                    </Badge>
                  </div>
                  <p data-testid={threadIndex === 0 ? 'text-assistant-answer' : undefined} className="mt-4 whitespace-pre-line text-base leading-7">
                    {item.answer}
                  </p>
                  {item.sourcesChanged && <p className="mt-3 text-xs text-[hsl(var(--destructive))]">A source has changed since this answer. Ask again for the current one.</p>}
                  <Feedback key={item.id} item={item} />
                  {item.citationsHidden ? (
                    <p data-testid={threadIndex === 0 ? 'text-citations-hidden' : undefined} className="mt-6 border-t border-[hsl(var(--border))] pt-4 text-xs text-[hsl(var(--muted-foreground))]">
                      Citations are turned off in workspace settings.
                    </p>
                  ) : (
                  <div className="mt-6 border-t border-[hsl(var(--border))] pt-4">
                    <div className="flex items-center gap-2 text-xs font-bold">
                      <Link2 size={14} className="text-[hsl(var(--primary))]" /> Sources
                    </div>
                    <div className="mt-3 flex flex-wrap gap-2">
                      {item.citations.map((c) => (
                        <Link
                          href={c.kind === 'document' ? `/documents?open=${c.id}` : `/knowledge/${c.id}`}
                          key={c.id}
                          data-testid={`button-source-${c.n - 1}`}
                          className="rounded-lg border border-[hsl(var(--border))] bg-[hsl(var(--card))] px-3 py-2 text-left text-xs font-semibold transition hover:border-[hsl(var(--primary)/.5)]"
                        >
                          [{c.n}] {c.title}
                          <span className="block font-normal text-[hsl(var(--muted-foreground))]">
                            {c.kind === 'document' ? `Uploaded by ${c.owner} · not verified` : `${c.owner} · verified ${c.verifiedAt}`}
                          </span>
                        </Link>
                      ))}
                      {item.sources.slice(item.citations.length).map((doc) => (
                        <Link
                          href="/documents"
                          key={doc}
                          className="rounded-lg border border-dashed border-[hsl(var(--border))] px-3 py-2 text-xs"
                        >
                          {doc}
                        </Link>
                      ))}
                      {!item.citations.length && (
                        <span className="text-xs text-[hsl(var(--muted-foreground))]">No verified sources matched.</span>
                      )}
                    </div>
                    <div className="mt-3 font-mono text-[10px] text-[hsl(var(--muted-foreground))]">
                      {item.generated ? 'Written by an AI service from these sources' : item.sources.length ? 'Quoted from the sources, without an AI service' : 'No source was used'} · {item.provider}
                    </div>
                  </div>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <div className="mt-8 rounded-xl border border-dashed border-[hsl(var(--border))] p-10 text-center">
              <MessageSquareText
                size={26}
                className="mx-auto text-[hsl(var(--muted-foreground))]"
              />
              <p className="mt-3 text-sm font-semibold">Your answer will carry its evidence.</p>
              <p className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">
                Ask about a process, owner, system, or decision.
              </p>
            </div>
          )}

          {suggestions.length > 0 && (
            <div className="mt-5 flex flex-wrap gap-2" aria-label="Suggested questions">
              {suggestions.map((text, i) => (
                <button
                  key={text}
                  type="button"
                  data-testid={`button-suggestion-${i}`}
                  disabled={ask.isPending}
                  onClick={() => submit(text)}
                  className="card-hover rounded-full border border-[hsl(var(--border))] bg-[hsl(var(--card))] px-3 py-1.5 text-xs font-semibold transition hover:border-[hsl(var(--primary)/.5)] hover:text-[hsl(var(--primary))] disabled:opacity-50"
                >
                  <Sparkles size={12} className="mr-1 inline" />
                  {text}
                </button>
              ))}
            </div>
          )}

          <div className="mt-5">
            <label htmlFor="assistant-question" className="sr-only">
              Ask a question
            </label>
            <div className="flex items-end gap-2 rounded-xl border border-[hsl(var(--input))] bg-[hsl(var(--background))] p-2 focus-within:ring-2 focus-within:ring-[hsl(var(--ring)/.3)]">
              <textarea
                id="assistant-question"
                aria-label="Ask a question"
                data-testid="textarea-assistant-question"
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && !event.shiftKey) {
                    event.preventDefault();
                    if (question.trim()) submit();
                  }
                }}
                placeholder="Who owns the release rollback protocol?"
                className="min-h-12 flex-1 resize-none bg-transparent px-2 py-2 text-sm outline-none"
              />
              <Button
                aria-label="Send question"
                data-testid="button-send-assistant-question"
                disabled={!question.trim() || ask.isPending}
                onClick={() => submit()}
                className="shrink-0"
              >
                {ask.isPending ? <RefreshCw size={16} className="animate-spin" /> : <Send size={16} />}
              </Button>
            </div>
          </div>
        </section>

        <aside className="space-y-5">
          <div className="gradient-ink relative overflow-hidden rounded-2xl border border-[hsl(210_20%_28%)] dark:border-[hsl(var(--border))] p-6 text-[hsl(42_32%_95%)] shadow-[0_26px_54px_-26px_hsl(212_36%_12%/.95)]">
            <span
              className="pointer-events-none absolute -right-14 -top-16 size-44 rounded-full opacity-40 blur-2xl"
              style={{ background: 'radial-gradient(circle, hsl(43 80% 60% / .5), transparent 70%)' }}
              aria-hidden
            />
            <div className="relative font-mono text-[10px] uppercase tracking-[.15em] text-[hsl(166_50%_68%)]">
              How it works
            </div>
            <div className="relative mt-5 space-y-5">
              <div className="flex gap-3">
                <span className="font-mono text-xs text-[hsl(43_66%_63%)]">01</span>
                <p className="text-sm leading-5 text-[hsl(42_20%_78%)]">
                  Looks in approved knowledge first, then in uploaded documents.
                </p>
              </div>
              <div className="flex gap-3">
                <span className="font-mono text-xs text-[hsl(43_66%_63%)]">02</span>
                <p className="text-sm leading-5 text-[hsl(42_20%_78%)]">
                  Answers from those sources and names them.
                </p>
              </div>
              <div className="flex gap-3">
                <span className="font-mono text-xs text-[hsl(43_66%_63%)]">03</span>
                <p className="text-sm leading-5 text-[hsl(42_20%_78%)]">
                  Shows uncertainty instead of inventing.
                </p>
              </div>
            </div>
          </div>

          {saved.length > 0 && (
            <div className="rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-5">
              <div className="text-xs font-bold">Your questions</div>
              <p className="mt-2 text-xs leading-5 text-[hsl(var(--muted-foreground))]">Your last 50 answers are kept for you. If you mark an answer as not helpful, reviewers can see its question and your note.</p>
              <Button variant="ghost" className="mt-2 px-0 text-xs" data-testid="button-clear-history" disabled={clear.isPending}
                onClick={() => window.confirm('Delete all your saved questions and answers? This cannot be undone.') && clear.mutate(undefined, { onSuccess: () => setFresh([]), onError: (e) => setError(e.message) })}>
                Delete them all
              </Button>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
