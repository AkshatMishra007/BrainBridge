'use client';

import React, { useDeferredValue, useState } from 'react';
import Link from 'next/link';
import {
  ArrowRight,
  BadgeCheck,
  BookOpen,
  Filter,
  PenLine,
  Plus,
  Search,
} from 'lucide-react';
import {
  Badge,
  Button,
  LoadingRows,
  PageHeader,
  QueryMessage,
} from '@/components/common';
import { KNOWLEDGE_PAGE_SIZE as PAGE_SIZE, useKnowledgePage, useListAreas } from '@/hooks/use-api';
import { knowledgeStatuses, knowledgeTypes } from '@/lib/workflow';

const STATUSES = [...knowledgeStatuses, 'Rejected'];

export default function KnowledgePage() {
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('All');
  const [type, setType] = useState('All');
  const [area, setArea] = useState('All');
  const deferredSearch = useDeferredValue(search);

  const [owner, setOwner] = useState('Everybody');
  const [due, setDue] = useState(false);
  const [page, setPage] = useState(0);

  const filters = {
    query: deferredSearch.trim() || undefined, status, type, area, owner: owner === 'Me' ? 'me' : undefined, overdue: due || undefined,
  };
  const filterKey = JSON.stringify(filters);
  React.useEffect(() => setPage(0), [filterKey]);
  const knowledgeQuery = useKnowledgePage({ ...filters, limit: PAGE_SIZE, offset: page * PAGE_SIZE });
  const areas = useListAreas().data ?? [];
  const items = knowledgeQuery.data?.items ?? [];
  const total = knowledgeQuery.data?.total ?? 0;
  const filtersActive = !!search.trim() || status !== 'All' || type !== 'All' || area !== 'All' || owner !== 'Everybody' || due;
  const clear = () => { setSearch(''); setStatus('All'); setType('All'); setArea('All'); setOwner('Everybody'); setDue(false); };

  return (
    <div>
      <PageHeader
        eyebrow={`Repository · ${total} ${total === 1 ? 'item' : 'items'}`}
        title="Knowledge, with a trail."
        description="Search the organization’s reusable memory. Every item carries its owner, source, verification state, and next review date."
        action={
          <div className="flex flex-wrap gap-2">
          <Link
            href="/knowledge/new"
            data-testid="link-write-knowledge"
            className="inline-flex items-center gap-2 rounded-xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] px-4 py-2.5 text-sm font-bold transition hover:bg-[hsl(var(--muted))]"
          >
            <PenLine size={16} /> Write it down
          </Link>
          <Link
            href="/interview"
            data-testid="link-capture-knowledge"
            className="gradient-primary inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-bold text-[hsl(var(--primary-foreground))] shadow-[0_12px_28px_-12px_hsl(var(--primary)/.9)] transition hover:brightness-[1.07]"
          >
            <Plus size={16} /> Capture knowledge
          </Link>
          </div>
        }
      />

      <div className="card-pop mb-5 flex flex-col gap-3 rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-3">
        <div className="relative min-w-0 flex-1">
          <Search
            className="absolute left-3 top-1/2 -translate-y-1/2 text-[hsl(var(--muted-foreground))]"
            size={17}
          />
          <input
            aria-label="Search knowledge"
            data-testid="input-search-knowledge"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search titles, people, areas, or terms..."
            className="h-10 w-full rounded-lg bg-[hsl(var(--muted)/.65)] pl-10 pr-3 text-sm outline-none placeholder:text-[hsl(var(--muted-foreground))] focus:ring-2 focus:ring-[hsl(var(--ring)/.3)]"
          />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Filter size={15} className="ml-1 text-[hsl(var(--muted-foreground))]" />
          {[
            {
              label: 'Status',
              value: status,
              set: setStatus,
              options: STATUSES,
              testid: 'select-knowledge-status',
              aria: 'Filter knowledge status',
            },
            {
              label: 'Type',
              value: type,
              set: setType,
              options: knowledgeTypes as readonly string[],
              testid: 'select-knowledge-type',
              aria: 'Filter knowledge type',
            },
            {
              label: 'Area',
              value: area,
              set: setArea,
              options: areas,
              testid: 'select-knowledge-area',
              aria: 'Filter knowledge area',
            },
            {
              label: 'Owner',
              value: owner,
              set: setOwner,
              options: ['Me'],
              testid: 'select-knowledge-owner',
              aria: 'Filter knowledge owner',
            },
          ].map((filter) => (
            <label
              key={filter.label}
              className="flex h-10 items-center gap-2 rounded-lg bg-[hsl(var(--muted)/.65)] pl-3 pr-2 transition focus-within:ring-2 focus-within:ring-[hsl(var(--ring)/.3)]"
            >
              <span className="font-mono text-[9px] font-bold uppercase tracking-[.12em] text-[hsl(var(--muted-foreground))]">
                {filter.label}
              </span>
              <select
                aria-label={filter.aria}
                data-testid={filter.testid}
                value={filter.value}
                onChange={(event) => filter.set(event.target.value)}
                className="h-full bg-transparent pr-1 text-sm font-semibold outline-none"
              >
                <option>{filter.label === 'Owner' ? 'Everybody' : 'All'}</option>
                {filter.options.map((option) => (
                  <option key={option}>{option}</option>
                ))}
              </select>
            </label>
          ))}
          <label className="flex h-10 items-center gap-2 rounded-lg bg-[hsl(var(--muted)/.65)] px-3 text-sm font-semibold">
            <input type="checkbox" data-testid="checkbox-overdue" checked={due} onChange={(e) => setDue(e.target.checked)} /> Review overdue
          </label>
        </div>
      </div>

      {knowledgeQuery.isLoading ? (
        <LoadingRows count={6} />
      ) : knowledgeQuery.isError ? (
        <QueryMessage error onRetry={() => knowledgeQuery.refetch()} />
      ) : items.length ? (
        <div className="card-pop overflow-hidden rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))]">
          <div className="hidden grid-cols-[1.5fr_.75fr_.75fr_.65fr_auto] gap-4 border-b border-[hsl(var(--border))] px-5 py-3 font-mono text-[10px] font-bold uppercase tracking-[.13em] text-[hsl(var(--muted-foreground))] md:grid">
            <span>Knowledge item</span>
            <span>Owner</span>
            <span>State</span>
            <span>Coverage</span>
            <span />
          </div>
          {items.map((item) => (
            <Link
              href={`/knowledge/${item.id}`}
              key={item.id}
              data-testid={`row-knowledge-${item.id}`}
              className="group cv-auto relative grid gap-3 border-b border-[hsl(var(--border))] px-5 py-4 transition last:border-0 hover:bg-[hsl(var(--muted)/.48)] md:grid-cols-[1.5fr_.75fr_.75fr_.65fr_auto] md:items-center md:gap-4"
            >
              <div className="flex items-start gap-3">
                <div className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg bg-[hsl(var(--primary)/.1)] text-[hsl(var(--primary))]">
                  <BookOpen size={15} />
                </div>
                <div className="min-w-0">
                  <div className="truncate text-sm font-bold">{item.title}</div>
                  <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-[hsl(var(--muted-foreground))]">
                    <span>{item.area}</span>
                    <span>·</span>
                    <span>{item.type}</span>
                    {item.confidentiality === 'Restricted' && <><span>·</span><span className="font-semibold">Restricted</span></>}
                  </div>
                </div>
              </div>
              <div className="pl-11 text-xs font-semibold text-[hsl(var(--muted-foreground))] md:pl-0">
                {item.owner}
              </div>
              <div className="pl-11 md:pl-0">
                <Badge
                  tone={
                    item.status === 'Verified'
                      ? 'teal'
                      : item.status === 'Review'
                      ? 'gold'
                      : item.status === 'Outdated'
                      ? 'red'
                      : 'neutral'
                  }
                >
                  {item.status === 'Verified' && <BadgeCheck size={12} />}
                  {item.status}
                </Badge>
                {item.reviewOverdue && <span className="mt-1 block text-[11px] text-[hsl(var(--destructive))]">Review overdue</span>}
              </div>
              <div className="pl-11 md:pl-0">
                <div className="flex items-center gap-2">
                  <div className="h-1.5 w-16 overflow-hidden rounded-full bg-[hsl(var(--muted))]">
                    <div
                      className="gradient-primary h-full rounded-full"
                      style={{ width: `${item.coverage}%` }}
                    />
                  </div>
                  <span className="font-mono text-[10px]">{item.coverage}%</span>
                </div>
              </div>
              <ArrowRight
                size={16}
                className="absolute right-5 text-[hsl(var(--muted-foreground))] transition group-hover:translate-x-1 md:static"
              />
            </Link>
          ))}
        </div>
      ) : !filtersActive ? (
        <div data-testid="empty-knowledge" className="card-pop animate-rise rounded-2xl border border-dashed border-[hsl(var(--border))] bg-[hsl(var(--card))] p-10 text-center">
          <BookOpen size={26} className="mx-auto text-[hsl(var(--primary))]" />
          <p className="mt-3 text-sm font-bold">Your repository is empty.</p>
          <p className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">
            Interview an expert to capture the first piece of knowledge.
          </p>
          <Link
            href="/interview"
            data-testid="link-empty-start-interview"
            className="gradient-primary mt-5 inline-flex items-center gap-2 rounded-xl px-4 py-2.5 text-sm font-bold text-[hsl(var(--primary-foreground))]"
          >
            Start an interview <ArrowRight size={15} />
          </Link>
        </div>
      ) : (
        <div data-testid="empty-knowledge-filtered" className="rounded-2xl border border-dashed border-[hsl(var(--border))] p-10 text-center">
          <p className="text-sm font-semibold">No items match these filters.</p>
          <button
            type="button"
            data-testid="button-clear-knowledge-filters"
            onClick={clear}
            className="mt-3 text-xs font-bold text-[hsl(var(--primary))] hover:underline"
          >
            Clear filters
          </button>
        </div>
      )}
      {total > PAGE_SIZE && (
        <nav aria-label="Pages" className="mt-4 flex items-center justify-end gap-3 text-sm">
          <span className="text-[hsl(var(--muted-foreground))]" data-testid="text-page">
            {page * PAGE_SIZE + 1}–{Math.min(total, (page + 1) * PAGE_SIZE)} of {total}
          </span>
          <Button variant="secondary" data-testid="button-previous-page" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button variant="secondary" data-testid="button-next-page" disabled={(page + 1) * PAGE_SIZE >= total} onClick={() => setPage(page + 1)}>Next</Button>
        </nav>
      )}
    </div>
  );
}
