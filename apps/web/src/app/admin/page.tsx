'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import {
  ArrowRight,
  BookOpen,
  GraduationCap,
  HeartHandshake,
  History,
  LockKeyhole,
  Palette,
  PenLine,
  Plus,
  Settings2,
  ShieldCheck,
  Trash2,
  UserCog,
  UsersRound,
  type LucideIcon,
} from 'lucide-react';
import { Badge, Button, LoadingRows, PageHeader } from '@/components/common';
import {
  useAddUser,
  useListActivity,
  useListKnowledge,
  useListUsers,
  useOrg,
  useRemoveUser,
  useResetDemo,
  useSession,
  useAuthOptions,
  useInvitations,
  useInvite,
  useResendInvitation,
  useUpdateUser,
  useWithdrawInvitation,
  useUpdateOrg,
  type OrgSettings,
  type OrgUser,
} from '@/hooks/use-api';
import { workspaceRoles } from '@/lib/workflow';
import { Modal, inputClass } from '@/components/modal';
import { cn } from '@/lib/utils';
import { ThemeSelector } from '@/components/theme';

type IconType = LucideIcon;

const ROLE_INFO: { role: string; icon: IconType; summary: string; can: string[] }[] = [
  {
    role: 'Admin',
    icon: LockKeyhole,
    summary: 'Owns the workspace, its people and trust settings.',
    can: ['Invite, deactivate and remove people, and change their roles', 'Change workspace settings', 'Reset demo data', 'Everything a Manager can do'],
  },
  {
    role: 'Manager',
    icon: BookOpen,
    summary: 'Owns continuity across areas and teams.',
    can: ['Plan knowledge transfers', 'Ask colleagues for interviews', 'Review and verify knowledge', 'Verify successor readiness'],
  },
  {
    role: 'Reviewer',
    icon: ShieldCheck,
    summary: 'Keeps published knowledge accurate.',
    can: ['Approve, edit or reject knowledge', 'Mark knowledge outdated or archive it', 'Plan transfers and ask for interviews', 'Verify successor readiness'],
  },
  {
    role: 'Employee',
    icon: UserCog,
    summary: 'Captures what they know.',
    can: ['Run interviews or write knowledge down', 'Edit their own knowledge', 'Upload documents', 'Ask the assistant'],
  },
  {
    role: 'Successor',
    icon: GraduationCap,
    summary: 'Takes over an area from an expert.',
    can: ['Work on transfer tasks assigned to them', 'Ask the assistant'],
  },
  {
    role: 'HR',
    icon: HeartHandshake,
    summary: 'Coordinates departures and handovers.',
    can: ['Plan knowledge transfers', 'Ask colleagues for interviews', 'See the risk of every area'],
  },
];

const TOGGLES = [
  ['showCitations', 'Show citations in assistant answers', 'Answers list the verified knowledge items they were drawn from.'],
  ['allowResume', 'Allow pausing and resuming interviews', 'Experts can leave an interview and pick it up later where they stopped.'],
  ['requireReviewNote', 'Require a note when rejecting or requesting changes', 'Reviewers must explain why, so owners know what to fix.'],
  ['aiProcessing', 'Use the AI service in interviews', 'If the server has a key for one, answers are sent to it to choose the next question and write the draft. Off: built-in rules do both.'],
  ['aiAnswers', 'Let the AI service write assistant answers', 'Matching knowledge and document passages are sent to it with the question. Restricted items never are. Off: answers quote the stored text.'],
] as const;

const initials = (name: string) =>
  name
    .split(' ')
    .filter(Boolean)
    .map((part) => part[0])
    .join('')
    .slice(0, 2)
    .toUpperCase();

export default function AdminPage() {
  const [tab, setTab] = useState('People');
  const tabs = ['People', 'Teams', 'Roles', 'Settings', 'Audit log'];
  const usersQuery = useListUsers();
  const session = useSession();
  const setRole = useUpdateUser();
  const reset = useResetDemo();
  const removeUser = useRemoveUser();
  const addUser = useAddUser();
  const activityQuery = useListActivity(100);
  const knowledgeQuery = useListKnowledge();
  const orgQuery = useOrg();
  const updateOrg = useUpdateOrg();

  const [adminMsg, setAdminMsg] = useState('');
  const [peopleError, setPeopleError] = useState('');
  const [inviteOpen, setInviteOpen] = useState(false);
  const [inviteName, setInviteName] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [invitePassword, setInvitePassword] = useState('');
  const [inviteRole, setInviteRole] = useState('Employee');
  const [inviteError, setInviteError] = useState('');
  const [orgName, setOrgName] = useState<string | null>(null);
  const [savedKey, setSavedKey] = useState('');
  const [pendingKey, setPendingKey] = useState('');
  const [settingsError, setSettingsError] = useState('');

  const isAdmin = session.data?.user.role === 'Admin';
  const canEmail = useAuthOptions().data?.email !== false;
  const invitations = useInvitations(isAdmin);
  const invite = useInvite();
  const resend = useResendInvitation();
  const withdraw = useWithdrawInvitation();
  const [byEmail, setByEmail] = useState(true);
  const [inviteTeam, setInviteTeam] = useState('');
  const [editing, setEditing] = useState<OrgUser | null>(null);
  const viaEmail = byEmail && canEmail;
  const closeInvite = () => { setInviteOpen(false); setInviteError(''); setInviteName(''); setInviteEmail(''); setInvitePassword(''); setInviteTeam(''); };
  const myId = session.data?.user.id;
  const isDemoOrg = ['org-acme', 'org-globex'].includes(session.data?.org.id ?? '');
  const people: OrgUser[] = usersQuery.data ?? [];
  const orgSettings = orgQuery.data?.settings ?? session.data?.settings;
  const currentOrgName = orgQuery.data?.org.name ?? session.data?.org.name ?? '';

  const saveSetting = (key: string, data: { name?: string; settings?: Partial<OrgSettings> }) => {
    setPendingKey(key);
    setSettingsError('');
    updateOrg.mutate(data, {
      onSuccess: () => {
        setSavedKey(key);
        if (key === 'name') setOrgName(null);
        window.setTimeout(() => setSavedKey((k) => (k === key ? '' : k)), 2000);
      },
      onError: (e) => setSettingsError(e.message),
      onSettled: () => setPendingKey(''),
    });
  };

  const ownedAreas = new Map<string, Set<string>>();
  for (const item of knowledgeQuery.data ?? []) {
    if (!ownedAreas.has(item.ownerId)) ownedAreas.set(item.ownerId, new Set());
    ownedAreas.get(item.ownerId)!.add(item.area);
  }
  const teamMap: Record<string, OrgUser[]> = {};
  for (const p of people) {
    const key = p.team?.trim() || 'Unassigned';
    (teamMap[key] ??= []).push(p);
  }
  const teams = Object.entries(teamMap).sort(([a], [b]) => a.localeCompare(b));

  return (
    <div>
      <PageHeader
        eyebrow="Control room"
        title="Make memory accountable."
        description="Manage access, ownership, and the context behind changes to your organization’s knowledge system."
        action={
          <Button
            variant="secondary"
            data-testid="button-invite-user"
            disabled={!isAdmin}
            title={isAdmin ? undefined : 'Only Admins can add people'}
            onClick={() => {
              setTab('People');
              setInviteOpen(true);
            }}
          >
            <Plus size={16} /> Invite teammate
          </Button>
        }
      />

      {adminMsg && (
        <div role="status" className="mb-4 rounded-lg bg-[hsl(var(--primary)/.1)] px-4 py-3 text-sm text-[hsl(var(--primary))]">
          {adminMsg}
        </div>
      )}
      {isAdmin && isDemoOrg && (
        <div className="mb-4 flex justify-end">
          <Button
            variant="ghost"
            data-testid="button-reset-demo"
            disabled={reset.isPending}
            onClick={() => {
              if (window.confirm('Reset all demo data to the seeded state? Interviews, reviews and transfers you created will be lost.')) {
                reset.mutate(undefined, {
                  onSuccess: () => setAdminMsg('Demo data reset to the seeded state.'),
                  onError: (e) => setAdminMsg(e.message),
                });
              }
            }}
          >
            {reset.isPending ? 'Resetting…' : 'Reset demo data'}
          </Button>
        </div>
      )}
      <div className="flex gap-1 overflow-x-auto border-b border-[hsl(var(--border))]">
        {tabs.map((item) => (
          <button
            key={item}
            data-testid={`button-admin-tab-${item.toLowerCase().replaceAll(' ', '-')}`}
            onClick={() => setTab(item)}
            className={cn(
              'whitespace-nowrap border-b-2 px-4 py-3 text-sm font-semibold transition',
              tab === item
                ? 'border-[hsl(var(--primary))] text-[hsl(var(--primary))]'
                : 'border-transparent text-[hsl(var(--muted-foreground))] hover:text-[hsl(var(--foreground))]'
            )}
          >
            {item}
          </button>
        ))}
      </div>

      {tab === 'People' && (
        <div className="card-pop mt-5 overflow-hidden rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))]">
          <div className="flex items-center justify-between border-b border-[hsl(var(--border))] p-5">
            <div>
              <h2 className="font-bold">Workspace people</h2>
              <p className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">
                Roles match the workspace model: Admin, Manager, Reviewer, Employee, Successor, HR.
              </p>
            </div>
            <Badge tone="teal">
              <UsersRound size={12} /> {people.filter((p) => p.active !== false).length} active
            </Badge>
          </div>
          {peopleError && (
            <div role="alert" className="border-b border-[hsl(var(--border))] bg-[hsl(var(--destructive)/.08)] px-5 py-3 text-xs text-[hsl(var(--destructive))]">
              {peopleError}
            </div>
          )}
          {usersQuery.isLoading && (
            <div className="p-5">
              <LoadingRows count={3} />
            </div>
          )}
          {people.map((person, index) => (
            <div
              key={person.id}
              data-testid={`row-admin-person-${index}`}
              className="flex flex-wrap items-center gap-3 border-b border-[hsl(var(--border))] px-5 py-4 last:border-0"
            >
              <div className="gradient-ink grid size-9 place-items-center rounded-full text-xs font-bold text-[hsl(var(--primary-foreground))] ring-2 ring-[hsl(var(--primary)/.22)]">
                {initials(person.name)}
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-sm font-bold">
                  {person.name}
                  {person.active === false && <Badge tone="red" className="ml-2">Deactivated</Badge>}
                  {person.id === myId && <span className="ml-2 text-xs font-normal text-[hsl(var(--muted-foreground))]">(you)</span>}
                </div>
                {person.email && <div className="truncate text-xs text-[hsl(var(--muted-foreground))]">{person.email}</div>}
                <div className="text-xs text-[hsl(var(--muted-foreground))]">{person.team || 'No team'}</div>
              </div>
              <span className="hidden text-xs text-[hsl(var(--muted-foreground))] sm:inline">{person.ownedItems} items owned</span>
              {isAdmin ? (
                <select
                  aria-label={`Role for ${person.name}`}
                  data-testid={`select-role-${index}`}
                  value={person.role}
                  disabled={setRole.isPending}
                  onChange={(e) => {
                    const role = e.target.value;
                    setPeopleError('');
                    setRole.mutate(
                      { id: person.id, role },
                      { onSuccess: () => setAdminMsg(`${person.name} is now ${role}.`), onError: (err) => setPeopleError(err.message) }
                    );
                  }}
                  className="h-8 rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] px-2 text-xs"
                >
                  {workspaceRoles.map((role) => (
                    <option key={role}>{role}</option>
                  ))}
                </select>
              ) : (
                <Badge tone={person.role === 'Admin' ? 'gold' : person.role === 'Reviewer' ? 'teal' : 'neutral'}>{person.role}</Badge>
              )}
              {isAdmin && (
                <Button variant="ghost" data-testid={`button-edit-person-${index}`} aria-label={`Edit ${person.name}`} onClick={() => { setPeopleError(''); setRole.reset(); setEditing(person); }}>
                  <PenLine size={14} /> Edit
                </Button>
              )}
            </div>
          ))}
          {isAdmin && (invitations.data ?? []).map((i) => (
            <div key={i.id} data-testid="row-invitation" className="flex flex-wrap items-center gap-3 border-t border-[hsl(var(--border))] px-5 py-4 text-sm">
              <div className="min-w-0 flex-1">
                <div className="truncate font-bold">{i.email}</div>
                <div className="text-xs text-[hsl(var(--muted-foreground))]">
                  Invited as {i.role} in {i.team} by {i.invitedBy} · {i.expired ? 'expired' : `valid until ${i.expires}`}
                </div>
              </div>
              <Button variant="secondary" className="px-3 py-1.5 text-xs" disabled={resend.isPending}
                onClick={() => resend.mutate(i.id, { onSuccess: () => setAdminMsg(`A new link was sent to ${i.email}.`), onError: (e) => setPeopleError(e.message) })}>Send again</Button>
              <Button variant="ghost" className="px-3 py-1.5 text-xs" data-testid="button-withdraw-invitation" disabled={withdraw.isPending}
                onClick={() => withdraw.mutate(i.id, { onSuccess: () => setAdminMsg(`The invitation for ${i.email} was withdrawn.`), onError: (e) => setPeopleError(e.message) })}>Withdraw</Button>
            </div>
          ))}
        </div>
      )}

      {tab === 'Teams' && (
        <div className="mt-5">
          {usersQuery.isLoading ? (
            <LoadingRows count={3} />
          ) : teams.length === 0 ? (
            <div className="card-pop rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-8 text-center text-sm text-[hsl(var(--muted-foreground))]">
              No teams yet. Add teammates to see them grouped here.
            </div>
          ) : (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {teams.map(([team, members], index) => {
                const areas = Array.from(new Set(members.flatMap((m) => Array.from(ownedAreas.get(m.id) ?? [])))).sort();
                return (
                  <div
                    key={team}
                    data-testid={`card-team-${index}`}
                    className="card-pop card-hover animate-rise rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-5"
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div className="grid size-10 place-items-center rounded-xl bg-[hsl(var(--primary)/.1)] text-[hsl(var(--primary))]">
                        <UsersRound size={18} />
                      </div>
                      <Badge tone="neutral">
                        {members.length} {members.length === 1 ? 'member' : 'members'}
                      </Badge>
                    </div>
                    <h2 className="mt-4 font-bold">{team}</h2>
                    <ul className="mt-3 space-y-2">
                      {members.map((m) => (
                        <li key={m.id} className="flex items-center gap-2 text-sm">
                          <span className="grid size-6 shrink-0 place-items-center rounded-full bg-[hsl(var(--primary)/.12)] text-[10px] font-bold text-[hsl(var(--primary))]">
                            {initials(m.name)}
                          </span>
                          <span className="min-w-0 flex-1 truncate">{m.name}</span>
                          <span className="text-xs text-[hsl(var(--muted-foreground))]">{m.role}</span>
                        </li>
                      ))}
                    </ul>
                    <div className="mt-4 font-mono text-[10px] uppercase tracking-[.14em] text-[hsl(var(--muted-foreground))]">
                      Knowledge areas owned
                    </div>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {areas.length ? (
                        areas.map((area) => (
                          <Badge key={area} tone="teal">
                            {area}
                          </Badge>
                        ))
                      ) : (
                        <span className="text-xs text-[hsl(var(--muted-foreground))]">No knowledge owned yet</span>
                      )}
                    </div>
                    <button
                      data-testid={`button-open-team-${index}`}
                      onClick={() => setTab('People')}
                      className="mt-5 text-xs font-bold text-[hsl(var(--primary))]"
                    >
                      View people <ArrowRight size={13} className="ml-1 inline" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {tab === 'Roles' && (
        <div className="mt-5">
          <div className="mb-4 rounded-xl border border-[hsl(var(--border))] bg-[hsl(var(--muted)/.6)] px-4 py-3 text-sm text-[hsl(var(--muted-foreground))]">
            <ShieldCheck size={14} className="mr-2 inline text-[hsl(var(--primary))]" />
            Separation of duties: nobody can approve knowledge they own.
          </div>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {ROLE_INFO.map(({ role, icon: RoleIcon, summary, can }, index) => {
              const count = people.filter((p) => p.role === role).length;
              return (
                <div
                  key={role}
                  data-testid={`card-role-${role.toLowerCase()}`}
                  className="card-pop card-hover flex flex-col rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-5"
                >
                  <div className="flex items-center justify-between">
                    <RoleIcon size={18} className="text-[hsl(var(--primary))]" />
                    <Badge tone={count ? 'teal' : 'neutral'}>
                      {count} {count === 1 ? 'person' : 'people'}
                    </Badge>
                  </div>
                  <h2 className="mt-4 font-bold">{role}</h2>
                  <p className="mt-1 text-sm text-[hsl(var(--muted-foreground))]">{summary}</p>
                  <ul className="mt-3 flex-1 space-y-1.5 text-sm">
                    {can.map((c) => (
                      <li key={c} className="flex gap-2">
                        <span className="mt-2 size-1.5 shrink-0 rounded-full bg-[hsl(var(--primary))]" />
                        {c}
                      </li>
                    ))}
                  </ul>
                  <button
                    data-testid={`button-edit-role-${index}`}
                    onClick={() => setTab('People')}
                    className="mt-5 self-start text-xs font-bold text-[hsl(var(--primary))]"
                  >
                    Manage people <ArrowRight size={13} className="ml-1 inline" />
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {tab === 'Settings' && (
        <div className="mt-5 max-w-2xl space-y-4">
          <div className="card-pop rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-5">
            <div className="flex items-center gap-3">
              <Palette size={18} className="text-[hsl(var(--primary))]" />
              <div>
                <h2 className="font-bold">Appearance</h2>
                <p className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">Choose how BrainBridge looks on this device.</p>
              </div>
            </div>
            <div className="mt-4"><ThemeSelector /></div>
          </div>

          <div className="card-pop rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-5">
            <div className="flex items-center justify-between gap-3">
              <div>
                <div className="font-mono text-[10px] uppercase tracking-[.14em] text-[hsl(var(--muted-foreground))]">Workspace</div>
                <h2 className="mt-1 font-bold">{currentOrgName || '…'}</h2>
              </div>
              <Badge tone="gold">{orgQuery.data?.org.plan ?? session.data?.org.plan ?? 'Free'} plan</Badge>
            </div>
            <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
              {(
                [
                  ['People', orgQuery.data?.stats?.people],
                  ['Knowledge items', orgQuery.data?.stats?.items],
                  ['Documents', orgQuery.data?.stats?.documents],
                  ['Interviews', orgQuery.data?.stats?.interviews],
                ] as const
              ).map(([label, value]) => (
                <div key={label} className="rounded-xl bg-[hsl(var(--muted)/.6)] p-3">
                  <div className="text-xl font-bold">{value ?? '–'}</div>
                  <div className="text-xs text-[hsl(var(--muted-foreground))]">{label}</div>
                </div>
              ))}
            </div>
          </div>

          <div className="card-pop rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-5">
            <div className="flex items-center gap-3">
              <Settings2 size={18} className="text-[hsl(var(--primary))]" />
              <div>
                <h2 className="font-bold">Workspace settings</h2>
                <p className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">
                  {isAdmin
                    ? 'Changes apply to everyone in the workspace and save immediately.'
                    : 'Read-only: only Admins can change these settings.'}
                </p>
              </div>
            </div>
            {settingsError && (
              <div role="alert" className="mt-4 rounded-lg bg-[hsl(var(--destructive)/.08)] px-3 py-2 text-xs text-[hsl(var(--destructive))]">
                {settingsError}
              </div>
            )}
            {!orgSettings ? (
              <div className="mt-4">
                <LoadingRows count={3} />
              </div>
            ) : (
              <div>
                <div className="mt-5 border-t border-[hsl(var(--border))] pt-4">
                  <label htmlFor="org-name" className="text-sm font-semibold">
                    Organization name
                    {savedKey === 'name' && <span className="ml-2 text-xs font-normal text-[hsl(var(--primary))]">Saved</span>}
                  </label>
                  <p className="text-xs text-[hsl(var(--muted-foreground))]">Shown across the workspace and on handover documents.</p>
                  <div className="flex gap-2">
                    <input
                      id="org-name"
                      data-testid="input-org-name"
                      disabled={!isAdmin}
                      value={orgName ?? currentOrgName}
                      onChange={(e) => setOrgName(e.target.value)}
                      className={cn(inputClass, 'h-10 flex-1 disabled:opacity-70')}
                    />
                    {isAdmin && (
                      <Button
                        className="mt-2"
                        data-testid="button-save-org-name"
                        disabled={orgName === null || !orgName.trim() || orgName.trim() === currentOrgName || pendingKey === 'name'}
                        onClick={() => saveSetting('name', { name: orgName!.trim() })}
                      >
                        {pendingKey === 'name' ? 'Saving…' : 'Save'}
                      </Button>
                    )}
                  </div>
                </div>

                <SettingRow
                  title="Re-verification interval"
                  detail="How long verified knowledge stays trusted before its owner is asked to re-verify it."
                  saved={savedKey === 'reviewIntervalDays'}
                >
                  <select
                    aria-label="Re-verification interval"
                    data-testid="select-review-interval"
                    disabled={!isAdmin || pendingKey === 'reviewIntervalDays'}
                    value={orgSettings.reviewIntervalDays}
                    onChange={(e) =>
                      saveSetting('reviewIntervalDays', {
                        settings: { reviewIntervalDays: Number(e.target.value) as OrgSettings['reviewIntervalDays'] },
                      })
                    }
                    className="h-9 rounded-lg border border-[hsl(var(--input))] bg-[hsl(var(--background))] px-2 text-sm disabled:opacity-70"
                  >
                    {[30, 60, 90, 180].map((d) => (
                      <option key={d} value={d}>
                        {d} days
                      </option>
                    ))}
                  </select>
                </SettingRow>

                {TOGGLES.map(([key, title, detail]) => (
                  <SettingRow key={key} title={title} detail={key.startsWith('ai') && orgQuery.data?.aiConfigured === false ? `${detail} This server has no key for an AI service at the moment, so this has no effect.` : detail} saved={savedKey === key}>
                    <Toggle
                      label={title}
                      testId={`toggle-${key}`}
                      checked={orgSettings[key]}
                      disabled={!isAdmin || pendingKey === key}
                      onChange={(v) => saveSetting(key, { settings: { [key]: v } })}
                    />
                  </SettingRow>
                ))}

                <SettingRow
                  title="Default interview mode"
                  detail="The mode new interviews start in. People can still switch per interview."
                  saved={savedKey === 'defaultInterviewMode'}
                >
                  <div
                    role="radiogroup"
                    aria-label="Default interview mode"
                    className="flex rounded-lg border border-[hsl(var(--border))] bg-[hsl(var(--muted)/.6)] p-0.5"
                  >
                    {(['text', 'voice'] as const).map((mode) => (
                      <button
                        key={mode}
                        type="button"
                        role="radio"
                        aria-checked={orgSettings.defaultInterviewMode === mode}
                        data-testid={`button-interview-mode-${mode}`}
                        disabled={!isAdmin || pendingKey === 'defaultInterviewMode'}
                        onClick={() =>
                          orgSettings.defaultInterviewMode !== mode &&
                          saveSetting('defaultInterviewMode', { settings: { defaultInterviewMode: mode } })
                        }
                        className={cn(
                          'rounded-md px-3 py-1.5 text-xs font-semibold capitalize transition disabled:cursor-not-allowed',
                          orgSettings.defaultInterviewMode === mode
                            ? 'bg-[hsl(var(--card))] text-[hsl(var(--primary))] shadow-sm'
                            : 'text-[hsl(var(--muted-foreground))]'
                        )}
                      >
                        {mode}
                      </button>
                    ))}
                  </div>
                </SettingRow>
              </div>
            )}
          </div>
        </div>
      )}

      {tab === 'Audit log' && (
        <div className="card-pop mt-5 rounded-2xl border border-[hsl(var(--border))] bg-[hsl(var(--card))] p-6">
          <div className="flex items-center gap-2 font-bold">
            <History size={17} className="text-[hsl(var(--primary))]" /> Audit context
          </div>
          <p className="mt-2 text-sm text-[hsl(var(--muted-foreground))]">
            The latest 100 events you may see.
          </p>
          <div className="mt-6 space-y-4">
            {activityQuery.isLoading ? (
              <LoadingRows count={3} />
            ) : activityQuery.data?.length ? (
              activityQuery.data.map((item) => (
                <div key={item.id} className="rounded-xl bg-[hsl(var(--muted)/.6)] p-4">
                  {item.href ? <Link href={item.href} className="text-sm font-semibold hover:underline">{item.title}</Link> : <div className="text-sm font-semibold">{item.title}</div>}
                  <div className="mt-1 text-xs text-[hsl(var(--muted-foreground))]">{item.detail}</div>
                  <div className="mt-2 font-mono text-[10px] text-[hsl(var(--muted-foreground))]">{item.time}</div>
                </div>
              ))
            ) : (
              <div className="rounded-xl bg-[hsl(var(--muted)/.6)] p-5 text-center text-xs text-[hsl(var(--muted-foreground))]">
                No audit events returned for this workspace.
              </div>
            )}
          </div>
        </div>
      )}

      {inviteOpen && (
        <Modal title="Add a teammate" onClose={closeInvite}>
          <form onSubmit={(e) => {
            e.preventDefault();
            setInviteError('');
            const done = { onError: (err: Error) => setInviteError(err.message) };
            if (viaEmail) invite.mutate({ email: inviteEmail.trim(), role: inviteRole, team: inviteTeam.trim() || undefined }, { ...done, onSuccess: (i) => { setAdminMsg(`${i.email} was sent an invitation.`); closeInvite(); } });
            else addUser.mutate({ name: inviteName.trim(), email: inviteEmail.trim(), password: invitePassword, role: inviteRole, team: inviteTeam.trim() || undefined }, { ...done, onSuccess: (u) => { setAdminMsg(`${u.name} can now sign in as ${u.email}.`); closeInvite(); } });
          }}>
            <p className="mt-2 text-xs text-[hsl(var(--muted-foreground))]">
              {viaEmail ? 'They get an email with a link and choose their own password.' : 'They sign in with this email and initial password. Share it with them securely; they can change it under Account.'}
            </p>
            {!viaEmail && (
              <>
                <label className="mt-5 block text-xs font-bold" htmlFor="invite-name">Name</label>
                <input id="invite-name" data-testid="input-invite-name" required minLength={2} value={inviteName} onChange={(e) => setInviteName(e.target.value)} className={inputClass} />
              </>
            )}
            <label className="mt-4 block text-xs font-bold" htmlFor="invite-email">Work email</label>
            <input id="invite-email" type="email" data-testid="input-invite-email" required value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)} className={inputClass} />
            {!viaEmail && (
              <>
                <label className="mt-4 block text-xs font-bold" htmlFor="invite-password">Initial password <span className="font-normal text-[hsl(var(--muted-foreground))]">(8+ characters)</span></label>
                <input id="invite-password" type="password" autoComplete="new-password" data-testid="input-invite-password" required minLength={8} value={invitePassword} onChange={(e) => setInvitePassword(e.target.value)} className={inputClass} />
              </>
            )}
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mt-4 block text-xs font-bold" htmlFor="invite-role">Role</label>
                <select id="invite-role" data-testid="select-invite-role" value={inviteRole} onChange={(e) => setInviteRole(e.target.value)} className={inputClass}>
                  {workspaceRoles.map((role) => <option key={role}>{role}</option>)}
                </select>
              </div>
              <div>
                <label className="mt-4 block text-xs font-bold" htmlFor="invite-team">Team</label>
                <input id="invite-team" data-testid="input-invite-team" list="team-list" placeholder="General" maxLength={80} value={inviteTeam} onChange={(e) => setInviteTeam(e.target.value)} className={inputClass} />
              </div>
            </div>
            {inviteError && <p role="alert" className="mt-3 text-xs text-[hsl(var(--destructive))]">{inviteError}</p>}
            {canEmail ? (
              <button type="button" data-testid="button-invite-other-way" onClick={() => setByEmail(!byEmail)} className="mt-4 text-xs font-bold text-[hsl(var(--primary))]">
                {byEmail ? 'Set a password for them instead' : 'Send an invitation by email instead'}
              </button>
            ) : <p className="mt-4 text-xs text-[hsl(var(--muted-foreground))]">Invitations by email are not possible, because this server cannot send email.</p>}
            <div className="mt-5 flex justify-end gap-2">
              <Button type="button" variant="ghost" data-testid="button-cancel-invite" onClick={closeInvite}>Cancel</Button>
              <Button type="submit" data-testid="button-submit-invite" disabled={invite.isPending || addUser.isPending}>
                {invite.isPending || addUser.isPending ? 'Please wait…' : viaEmail ? 'Send invitation' : 'Add to workspace'}
              </Button>
            </div>
          </form>
        </Modal>
      )}
      <datalist id="team-list">{teams.map(([team]) => <option key={team} value={team} />)}</datalist>

      {editing && (
        <Modal title={`Edit ${editing.name}`} onClose={() => setEditing(null)}>
          <form onSubmit={(e) => {
            e.preventDefault();
            setRole.mutate({ id: editing.id, name: editing.name.trim(), team: (editing.team ?? '').trim() }, { onSuccess: (u) => { setAdminMsg(`${u.name} was saved.`); setEditing(null); }, onError: (err) => setPeopleError(err.message) });
          }}>
            <label className="mt-5 block text-xs font-bold" htmlFor="edit-name">Name</label>
            <input id="edit-name" data-testid="input-edit-name" required minLength={2} maxLength={100} value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.target.value })} className={inputClass} />
            <label className="mt-4 block text-xs font-bold" htmlFor="edit-team">Team</label>
            <input id="edit-team" data-testid="input-edit-team" list="team-list" maxLength={80} value={editing.team ?? ''} onChange={(e) => setEditing({ ...editing, team: e.target.value })} className={inputClass} />
            {peopleError && <p role="alert" className="mt-3 text-sm text-[hsl(var(--destructive))]">{peopleError}</p>}
            <Button type="submit" data-testid="button-save-person" className="mt-5 w-full" disabled={setRole.isPending}>Save</Button>
          </form>
          {editing.id !== myId && (
            <div className="mt-6 space-y-3 border-t border-[hsl(var(--border))] pt-5 text-xs text-[hsl(var(--muted-foreground))]">
              <p>{editing.active === false ? 'This person cannot sign in.' : 'Deactivating signs this person out and keeps their knowledge, interviews and transfers. Use it when somebody leaves.'}</p>
              <Button variant="secondary" className="w-full" data-testid="button-toggle-active" disabled={setRole.isPending}
                onClick={() => setRole.mutate({ id: editing.id, active: editing.active === false }, {
                  onSuccess: (u) => { setAdminMsg(`${u.name} was ${u.active ? 'reactivated' : 'deactivated'}.`); setEditing(null); }, onError: (err) => setPeopleError(err.message),
                })}>{editing.active === false ? 'Reactivate' : 'Deactivate'}</Button>
              <Button variant="ghost" className="w-full text-[hsl(var(--destructive))]" data-testid="button-remove-person" disabled={removeUser.isPending}
                onClick={() => {
                  if (!window.confirm(`Delete ${editing.name}'s account? Their interviews, with all answers and handover documents, are deleted too. Their knowledge items stay without an owner. This cannot be undone.`)) return;
                  removeUser.mutate(editing.id, { onSuccess: () => { setAdminMsg(`${editing.name} was removed from the workspace.`); setEditing(null); }, onError: (err) => setPeopleError(err.message) });
                }}><Trash2 size={14} /> Delete the account and its interviews</Button>
            </div>
          )}
        </Modal>
      )}
    </div>
  );
}

function Toggle({
  checked,
  disabled,
  onChange,
  label,
  testId,
}: {
  checked: boolean;
  disabled?: boolean;
  onChange: (value: boolean) => void;
  label: string;
  testId: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      data-testid={testId}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        'relative h-6 w-11 shrink-0 rounded-full transition disabled:cursor-not-allowed disabled:opacity-60',
        checked ? 'bg-[hsl(var(--primary))]' : 'bg-[hsl(var(--muted))] ring-1 ring-inset ring-[hsl(var(--border))]'
      )}
    >
      <span
        className={cn(
          'absolute top-0.5 size-5 rounded-full bg-[hsl(var(--card))] shadow transition-all',
          checked ? 'left-[22px]' : 'left-0.5'
        )}
      />
    </button>
  );
}

function SettingRow({ title, detail, saved, children }: { title: string; detail: string; saved?: boolean; children: React.ReactNode }) {
  return (
    <div className="mt-4 flex items-center justify-between gap-4 border-t border-[hsl(var(--border))] pt-4">
      <div className="min-w-0">
        <div className="text-sm font-semibold">
          {title}
          {saved && <span className="ml-2 text-xs font-normal text-[hsl(var(--primary))]">Saved</span>}
        </div>
        <p className="text-xs text-[hsl(var(--muted-foreground))]">{detail}</p>
      </div>
      {children}
    </div>
  );
}
