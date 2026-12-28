'use client';

import React, { type ReactNode, useMemo, useRef, useState } from 'react';
import Link, { useLinkStatus } from 'next/link';
import { usePathname } from 'next/navigation';
import {
  Activity as ActivityIcon,
  AlertTriangle,
  BookOpen,
  BrainCircuit,
  CircleHelp,
  FileCheck2,
  FolderOpen,
  Headphones,
  LayoutDashboard,
  LoaderCircle,
  Menu,
  MessageSquareText,
  MoreHorizontal,
  Network,
  Settings2,
  Sparkles,
  X,
  type LucideIcon,
} from 'lucide-react';
import { useGetDashboardSummary, useHealthCheck, useListActivity, useLogout, useMyTasks, usePrefetchTab, useSession } from '@/hooks/use-api';
import { PUBLIC_PAGES } from '@/lib/public-pages';
import { productLoop } from '@/lib/workflow';
import { cn } from '@/lib/utils';
import { ThemeToggle } from '@/components/theme';

type IconType = LucideIcon;

type NavItem = {
  href: string;
  label: string;
  icon: IconType;
  exact?: boolean;
  children?: { href: string; label: string; icon: IconType }[];
};

// Primary navigation follows Document 08 §3 (frozen information architecture):
// Dashboard → Knowledge (Review Queue) → AI Interview → Risk → Transfers → Assistant → Documents → Administration.
const navItems: NavItem[] = [
  { href: '/', label: 'Dashboard', icon: LayoutDashboard, exact: true },
  {
    href: '/knowledge',
    label: 'Knowledge',
    icon: BookOpen,
    children: [{ href: '/review', label: 'Review queue', icon: FileCheck2 }],
  },
  { href: '/interview', label: 'AI Interview', icon: Headphones },
  { href: '/risk', label: 'Risk', icon: AlertTriangle },
  { href: '/transfers', label: 'Transfers', icon: Network },
  { href: '/assistant', label: 'Assistant', icon: MessageSquareText },
  { href: '/documents', label: 'Documents', icon: FolderOpen },
  { href: '/admin', label: 'Administration', icon: Settings2 },
];

/** The icon of a tab. Turns into a spinner from the click until the tab opens, if that is not at once. */
function NavIcon({ icon: Icon, size, selected }: { icon: IconType; size: number; selected: boolean }) {
  const { pending } = useLinkStatus();
  if (pending) return <LoaderCircle size={size} aria-label="Opening" className="animate-spin text-[hsl(var(--primary))]" />;
  return <Icon size={size} strokeWidth={selected ? 2.4 : 1.8} />;
}

const REST_MS = 60; // the pointer only passes over a link in less time than this

export function Shell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  // Sign-in pages render without the app chrome (and without calling protected APIs).
  if (PUBLIC_PAGES.includes(pathname ?? '')) return <>{children}</>;
  return <AppShell>{children}</AppShell>;
}

function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [notesOpen, setNotesOpen] = useState(false);
  const health = useHealthCheck();
  const summary = useGetDashboardSummary();
  const activity = useListActivity();
  const todo = useMyTasks().data ?? [];
  const session = useSession();
  const logout = useLogout();
  const prefetchTab = usePrefetchTab();
  const rest = useRef<ReturnType<typeof setTimeout>>(undefined);
  const prefetch = (href: string) => ({
    onPointerEnter: () => { rest.current = setTimeout(() => prefetchTab(href), REST_MS); },
    onPointerLeave: () => clearTimeout(rest.current),
  });
  const me = session.data?.user;
  const initials = (me?.name ?? '··').split(' ').map((p) => p[0]).join('').slice(0, 2);

  const reviewCount = summary.data?.reviewCount ?? 0;
  const activityItems = activity.data ?? [];

  const activeItem = navItems.find((item) =>
    item.exact ? pathname === item.href : pathname.startsWith(item.href)
  );
  const activeChild = navItems
    .flatMap((item) => item.children ?? [])
    .find((child) => pathname.startsWith(child.href));
  const activeLabel =
    activeChild?.label ?? activeItem?.label ?? (pathname.startsWith('/handover') ? 'Handover document' : pathname === '/account' ? 'Account' : 'Dashboard');

  const loopStep = useMemo(
    () => productLoop.find((item) => pathname.startsWith(item.href)),
    [pathname]
  );

  return (
    <div className="noise mesh min-h-[100dvh] bg-[hsl(var(--background))]">
      <aside data-print-hide
        className={cn(
          'surface-sidebar fixed inset-y-0 left-0 z-40 flex w-[250px] flex-col border-r border-[hsl(var(--border))] px-3.5 py-4 backdrop-blur-xl transition-transform duration-300 overflow-y-auto custom-scrollbar lg:translate-x-0',
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        )}
      >
        <div className="flex items-center gap-3 px-2 shrink-0">
          <div className="gradient-primary grid size-10 place-items-center rounded-xl text-[hsl(var(--primary-foreground))] shadow-[0_10px_24px_-10px_hsl(var(--primary)/.9)]">
            <BrainCircuit size={20} />
          </div>
          <div>
            <div className="text-[15px] font-bold tracking-[-.03em]">BrainBridge</div>
            <div className="font-mono text-[9px] uppercase tracking-[.18em] text-[hsl(var(--muted-foreground))]">
              Continuity OS
            </div>
          </div>
          <button
            aria-label="Close navigation"
            data-testid="button-close-navigation"
            onClick={() => setMobileOpen(false)}
            className="ml-auto rounded-md p-1 text-[hsl(var(--muted-foreground))] lg:hidden"
          >
            <X size={16} />
          </button>
        </div>

        <div className="mt-5 px-2 font-mono text-[9px] font-bold uppercase tracking-[.18em] text-[hsl(var(--muted-foreground))] shrink-0">
          Workspace
        </div>
        <nav className="mt-2 space-y-0.5 shrink-0">
          {navItems.map((item) => {
            const selected =
              (item.exact ? pathname === item.href : pathname.startsWith(item.href)) ||
              (item.children?.some((child) => pathname.startsWith(child.href)) ?? false);
            return (
              <React.Fragment key={item.href}>
                {item.href === '/admin' && (
                  <div className="my-2.5 flex items-center gap-2 px-1 pt-1" aria-hidden>
                    <span className="h-px flex-1 bg-[hsl(var(--border))]" />
                    <span className="font-mono text-[9px] font-bold uppercase tracking-[.18em] text-[hsl(var(--muted-foreground))]">
                      Admin
                    </span>
                    <span className="h-px flex-1 bg-[hsl(var(--border))]" />
                  </div>
                )}
                <Link
                  href={item.href}
                  {...prefetch(item.href)}
                  onClick={() => setMobileOpen(false)}
                  data-testid={`link-nav-${item.label.toLowerCase().replaceAll(' ', '-')}`}
                  className={cn(
                    'group relative flex items-center gap-2.5 rounded-xl px-3 py-2 text-[13px] font-semibold transition',
                    selected
                      ? 'bg-[hsl(var(--primary)/.10)] text-[hsl(var(--primary))] shadow-[inset_0_0_0_1px_hsl(var(--primary)/.16)]'
                      : 'text-[hsl(var(--muted-foreground))] hover:bg-[hsl(var(--muted))] hover:text-[hsl(var(--foreground))]'
                  )}
                >
                  {selected && (
                    <span className="gradient-primary absolute left-0 top-1/2 h-5 w-1 -translate-y-1/2 rounded-r-full" />
                  )}
                  <NavIcon icon={item.icon} size={17} selected={selected} />
                  <span>{item.label}</span>
                </Link>
                {item.children?.map((child) => {
                  const childSelected = pathname.startsWith(child.href);
                  return (
                    <Link
                      href={child.href}
                      key={child.href}
                      {...prefetch(child.href)}
                      onClick={() => setMobileOpen(false)}
                      data-testid={`link-nav-${child.label.toLowerCase().replaceAll(' ', '-')}`}
                      className={cn(
                        'group ml-4 flex items-center gap-2.5 rounded-r-lg border-l-2 py-1.5 pl-3.5 pr-2.5 text-[13px] font-semibold transition',
                        childSelected
                          ? 'border-[hsl(var(--primary))] bg-[hsl(var(--primary)/.06)] text-[hsl(var(--primary))]'
                          : 'border-[hsl(var(--border))] text-[hsl(var(--muted-foreground))] hover:border-[hsl(var(--primary)/.45)] hover:text-[hsl(var(--foreground))]'
                      )}
                    >
                      <NavIcon icon={child.icon} size={15} selected={childSelected} />
                      <span>{child.label}</span>
                      {reviewCount > 0 && (
                        <span className="ml-auto rounded-full bg-[hsl(var(--accent)/.22)] px-2 py-0.5 font-mono text-[10px] font-bold text-[hsl(30_72%_31%)] dark:text-[hsl(40_90%_68%)] ring-1 ring-[hsl(var(--accent)/.35)]">
                          {String(reviewCount).padStart(2, '0')}
                        </span>
                      )}
                    </Link>
                  );
                })}
              </React.Fragment>
            );
          })}
        </nav>

        <div className="mt-auto pt-3 shrink-0">
          <div className="card-pop rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-3">
            <div className="flex items-center gap-2">
              <span
                className={cn(
                  'size-2 rounded-full',
                  health.isError
                    ? 'bg-[hsl(var(--destructive))]'
                    : 'animate-pulse-ring bg-[hsl(var(--primary))]'
                )}
              />
              <span className="font-mono text-[9px] font-bold uppercase tracking-[.13em] text-[hsl(var(--muted-foreground))]">
                {health.isError ? 'API not reachable' : health.isSuccess ? 'API connected' : 'Connecting'}
              </span>
            </div>
            <p className="mt-1.5 text-[11px] leading-4 text-[hsl(var(--muted-foreground))]">
              {loopStep
                ? `${loopStep.step} ${loopStep.title} · ${loopStep.detail}`
                : 'Memory is a team sport. Keep the signal moving.'}
            </p>
          </div>
        </div>

        <div className="relative mt-2.5 shrink-0 border-t border-[hsl(var(--border))] px-1 pt-2.5 pb-1">
          {userMenuOpen && (
            <div className="absolute bottom-full left-0 mb-2 w-full rounded-xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-3 shadow-xl animate-rise z-50">
              <div className="text-xs font-bold text-[hsl(var(--foreground))]">{me?.name}</div>
              <div className="text-[11px] text-[hsl(var(--muted-foreground))] truncate">{me?.email} · {session.data?.org.name}</div>
              <div className="mt-2 space-y-1 border-t border-[hsl(var(--border))] pt-2">
                <Link
                  href="/account"
                  data-testid="link-account"
                  onClick={() => setUserMenuOpen(false)}
                  className="block py-1 text-xs font-semibold text-[hsl(var(--muted-foreground))] hover:text-[hsl(var(--foreground))]"
                >
                  Account and password
                </Link>
                <Link
                  href="/admin"
                  onClick={() => setUserMenuOpen(false)}
                  className="block py-1 text-xs font-semibold text-[hsl(var(--muted-foreground))] hover:text-[hsl(var(--foreground))]"
                >
                  Workspace settings
                </Link>
                <button
                  data-testid="button-sign-out"
                  disabled={logout.isPending}
                  onClick={() => logout.mutate(undefined, { onSuccess: () => (window.location.href = '/login') })}
                  className="w-full py-1 text-left text-xs font-semibold text-[hsl(var(--destructive))] hover:opacity-80"
                >
                  Sign out
                </button>
                {logout.isError && (
                  <p role="alert" className="text-[11px] text-[hsl(var(--destructive))]">
                    You are still signed in. Please try again.
                  </p>
                )}
              </div>
            </div>
          )}

          <div
            onClick={() => setUserMenuOpen((prev) => !prev)}
            className="flex items-center gap-2.5 rounded-lg p-1.5 cursor-pointer hover:bg-[hsl(var(--muted)/.6)] transition"
          >
            <div className="gradient-ink grid size-9 shrink-0 place-items-center rounded-full text-xs font-bold text-[hsl(var(--primary-foreground))] ring-2 ring-[hsl(var(--primary)/.25)]">
              {initials}
            </div>
            <div className="min-w-0 flex-1">
              <div className="truncate text-xs font-bold">{me?.name ?? 'Loading…'}</div>
              <div className="truncate text-[10px] text-[hsl(var(--muted-foreground))]">{me ? `${me.role} · ${session.data?.org.name}` : ''}</div>
            </div>
            <button
              aria-label="Open user menu"
              data-testid="button-user-menu"
              className="text-[hsl(var(--muted-foreground))] hover:text-[hsl(var(--foreground))] p-1"
            >
              <MoreHorizontal size={16} />
            </button>
          </div>
        </div>
      </aside>

      {mobileOpen && (
        <button
          aria-label="Close menu overlay"
          data-testid="button-close-overlay"
          onClick={() => setMobileOpen(false)}
          className="fixed inset-0 z-30 bg-[hsl(var(--overlay)/.35)] lg:hidden"
        />
      )}

      <div className="lg:pl-[250px] print:pl-0">
        <header data-print-hide className="sticky top-0 z-20 flex h-[68px] items-center justify-between border-b border-[hsl(var(--border))] bg-[hsl(var(--background)/.75)] px-4 shadow-[0_8px_24px_-22px_hsl(212_31%_15%/.6)] backdrop-blur-xl sm:px-7">
          <div className="flex items-center gap-3">
            <button
              aria-label="Open navigation"
              data-testid="button-open-navigation"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg p-2 text-[hsl(var(--muted-foreground))] hover:bg-[hsl(var(--muted))] lg:hidden"
            >
              <Menu size={20} />
            </button>
            <div className="flex items-center gap-2 text-sm font-bold text-[hsl(var(--foreground))]">
              <span className="size-1.5 rounded-full bg-[hsl(var(--primary))]" />
              {activeLabel}
            </div>
          </div>
          <div className="relative flex items-center gap-2 sm:gap-3">
            <Link
              href="/assistant"
              data-testid="link-header-assistant"
              className="card-pop hidden items-center gap-2 rounded-xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] px-3.5 py-2 text-xs font-semibold text-[hsl(var(--foreground))] transition hover:border-[hsl(var(--primary)/.45)] hover:bg-[hsl(var(--primary-soft))] sm:flex"
            >
              <Sparkles size={14} className="text-[hsl(var(--primary))]" /> Ask your memory
            </Link>
            <ThemeToggle />
            <button
              aria-label="Help center"
              data-testid="button-help"
              onClick={() => {
                setHelpOpen((open) => !open);
                setNotesOpen(false);
              }}
              className="rounded-lg p-2 text-[hsl(var(--muted-foreground))] hover:bg-[hsl(var(--muted))]"
            >
              <CircleHelp size={18} />
            </button>
            <button
              aria-label="Notifications"
              data-testid="button-notifications"
              onClick={() => {
                setNotesOpen((open) => !open);
                setHelpOpen(false);
              }}
              className="relative rounded-lg p-2 text-[hsl(var(--muted-foreground))] hover:bg-[hsl(var(--muted))]"
            >
              <ActivityIcon size={18} />
              {todo.length > 0 && (
                <span data-testid="dot-todo" className="absolute right-1.5 top-1.5 size-1.5 rounded-full bg-[hsl(var(--accent))]" />
              )}
            </button>

            {helpOpen && (
              <div className="absolute right-0 top-12 z-30 w-[min(92vw,360px)] rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-4 shadow-2xl animate-rise">
                <div className="flex items-start justify-between">
                  <div>
                    <div className="font-mono text-[10px] font-bold uppercase tracking-[.16em] text-[hsl(var(--primary))]">
                      How knowledge moves
                    </div>
                    <p className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">
                      Capture, verify, store, protect, transfer, then reuse.
                    </p>
                  </div>
                  <button aria-label="Close help" onClick={() => setHelpOpen(false)}>
                    <X size={15} />
                  </button>
                </div>
                <div className="mt-3 space-y-1">
                  {productLoop.map((item) => (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={() => setHelpOpen(false)}
                      className="flex items-start gap-3 rounded-lg px-2 py-2 hover:bg-[hsl(var(--muted)/.7)]"
                    >
                      <span className="font-mono text-[10px] text-[hsl(var(--primary))]">{item.step}</span>
                      <span>
                        <span className="block text-xs font-bold">{item.title}</span>
                        <span className="block text-[11px] text-[hsl(var(--muted-foreground))]">{item.detail}</span>
                      </span>
                    </Link>
                  ))}
                </div>
              </div>
            )}

            {notesOpen && (
              <div className="absolute right-0 top-12 z-30 w-[min(92vw,360px)] rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-4 shadow-2xl animate-rise">
                <div className="flex items-start justify-between">
                  <div className="text-sm font-bold">{todo.length ? 'Waiting for you' : 'Activity'}</div>
                  <button aria-label="Close notifications" onClick={() => setNotesOpen(false)}>
                    <X size={15} />
                  </button>
                </div>
                {todo.length > 0 && (
                  <>
                    <div className="mt-3 max-h-72 space-y-1 overflow-y-auto" data-testid="list-todo">
                      {todo.map((item, n) => (
                        <Link key={n} href={item.href} onClick={() => setNotesOpen(false)} className="block rounded-lg px-2 py-2 hover:bg-[hsl(var(--muted)/.7)]">
                          <span className="block text-xs font-semibold">{item.title}</span>
                          <span className="block text-[11px] text-[hsl(var(--muted-foreground))]">{item.detail}</span>
                        </Link>
                      ))}
                    </div>
                    <div className="mt-4 border-t border-[hsl(var(--border))] pt-3 text-sm font-bold">Activity</div>
                  </>
                )}
                <div className="mt-3 space-y-3">
                  {activityItems.length ? (
                    activityItems.slice(0, 5).map((item) => (
                      <div key={item.id} className="border-b border-[hsl(var(--border))] pb-3 last:border-0 last:pb-0">
                        {item.href
                          ? <Link href={item.href} onClick={() => setNotesOpen(false)} className="text-xs font-semibold hover:text-[hsl(var(--primary))] hover:underline">{item.title}</Link>
                          : <div className="text-xs font-semibold">{item.title}</div>}
                        <div className="mt-0.5 text-[11px] text-[hsl(var(--muted-foreground))]">{item.detail}</div>
                        <div className="mt-1 font-mono text-[10px] text-[hsl(var(--muted-foreground))]">{item.time}</div>
                      </div>
                    ))
                  ) : (
                    <p className="text-xs text-[hsl(var(--muted-foreground))]">No activity yet.</p>
                  )}
                </div>
              </div>
            )}
          </div>
        </header>
        <main className="mx-auto max-w-[1440px] print:max-w-none print:p-0 px-4 py-7 sm:px-7 lg:px-10 lg:py-9">{children}</main>
      </div>
    </div>
  );
}
