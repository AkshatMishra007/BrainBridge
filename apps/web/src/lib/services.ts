/**
 * BrainBridge domain services. Every function takes the authenticated user
 * and only ever touches records with `orgId === user.orgId`.
 */
import { HttpError, requireRole } from './auth';
import { hashPassword, verifyPassword } from './password';
import {
  audit, db, fillEvent, mutate, newId,
  orgSettings, DEFAULT_ORG_SETTINGS,
  type AuditEvent, type DocumentRecord, type EventRef, type InterviewRecord, type KnowledgeRecord, type OrgSettings, type Role,
  type PendingSignupRecord, type StoreShape, type TransferRecord, type User,
} from './store';
import { extractText } from './ingest';
import { extractKnowledge, nextQuestion, openingQuestion, scoreAnswer, INTERVIEW_PROVIDER, SLOTS } from './interview-engine';

const DAY = 86_400_000;
export const REVIEWERS: Role[] = ['Reviewer', 'Manager', 'Admin'];
const PLANNERS: Role[] = ['Manager', 'HR', 'Admin'];

// ---------------------------------------------------------------- formatting

export function relative(iso: string) {
  const diff = Date.now() - new Date(iso).getTime();
  const mins = Math.round(diff / 60_000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`;
  const days = Math.round(hours / 24);
  if (days === 1) return 'Yesterday';
  return `${days} days ago`;
}

export function fmtDate(iso: string | null | undefined) {
  if (!iso) return null;
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: '2-digit', year: 'numeric' });
}

function nameOf(store: StoreShape, id: string | null | undefined) {
  return store.users.find((u) => u.id === id)?.name ?? 'Unassigned';
}

function canSeeRestricted(user: User, item: KnowledgeRecord) {
  return item.confidentiality !== 'Restricted' || item.ownerId === user.id || ['Admin', 'Manager', 'Reviewer'].includes(user.role);
}

/** Tenant + permission filter used by every read path, including RAG. */
function visibleKnowledge(user: User) {
  return db().knowledge.filter((k) => k.orgId === user.orgId && canSeeRestricted(user, k));
}

function isHiddenItem(store: StoreShape, user: User, id: string | null | undefined) {
  const k = store.knowledge.find((x) => x.id === id);
  return Boolean(k) && !canSeeRestricted(user, k!);
}

/** A document linked to a Restricted item the person may not see is hidden, even from its uploader. */
function canSeeDocument(store: StoreShape, user: User, d: DocumentRecord) {
  return (d.linkedKnowledgeIds ?? []).every((id) => {
    const k = store.knowledge.find((x) => x.id === id);
    return !k || canSeeRestricted(user, k);
  });
}

// What an event or task mentions. Permission is checked when it is shown. Policy, as in apps/api/app/disclosure.py:
// whoever may not open a Restricted item is not told that it exists, so its tasks and events are left out and every
// number is counted from what the person may see.
const itemRef = (k: { id: string; title: string }, text = `"${k.title}"`, hidden = 'a restricted item'): EventRef => ({ kind: 'knowledge', id: k.id, text, hidden });
const documentRef = (d: DocumentRecord): EventRef => ({ kind: 'document', id: d.id, text: d.name, hidden: 'a document' });

function serializeKnowledge(store: StoreShape, user: User, k: KnowledgeRecord) {
  return {
    id: k.id,
    title: k.title,
    type: k.type,
    area: k.area,
    owner: nameOf(store, k.ownerId),
    ownerId: k.ownerId,
    status: k.status,
    confidentiality: k.confidentiality,
    updatedAt: relative(k.updatedAt),
    reviewDate: fmtDate(k.reviewDate),
    coverage: k.coverage,
    description: k.description,
    steps: k.steps,
    exceptions: k.exceptions,
    contacts: k.contacts,
    gaps: k.gaps,
    source: k.source,
    sourceInterviewId: k.sourceInterviewId ?? null,
    verifiedAt: fmtDate(k.verifiedAt),
    verifiedBy: k.verifiedBy ? nameOf(store, k.verifiedBy) : null,
    reviewNote: k.reviewNote ?? null,
    documents: store.documents
      .filter((d) => d.orgId === k.orgId && (d.linkedKnowledgeIds ?? []).includes(k.id) && canSeeDocument(store, user, d))
      .map((d) => ({ id: d.id, name: d.name, type: d.type, status: d.status })),
    versions: k.versions.map((v) => ({ version: v.version, editedBy: nameOf(store, v.editedBy), at: fmtDate(v.at) })),
  };
}

// ---------------------------------------------------------------- session

export function sessionInfo(user: User) {
  const store = db();
  const org = store.orgs.find((o) => o.id === user.orgId)!;
  return {
    user: { id: user.id, name: user.name, email: user.email, role: user.role, team: user.team },
    org: { id: org.id, name: org.name, plan: org.plan },
    settings: orgSettings(org),
  };
}

// ---------------------------------------------------------------- organization

export function getOrg(user: User) {
  const store = db();
  const org = store.orgs.find((o) => o.id === user.orgId)!;
  const users = store.users.filter((u) => u.orgId === user.orgId);
  const items = visibleKnowledge(user).filter((k) => !['Archived', 'Rejected'].includes(k.status));
  return {
    org: { id: org.id, name: org.name, plan: org.plan },
    settings: orgSettings(org),
    stats: {
      people: users.length,
      items: items.length,
      documents: store.documents.filter((d) => d.orgId === user.orgId && canSeeDocument(store, user, d)).length,
      interviews: store.interviews.filter((i) => i.orgId === user.orgId && !isHiddenItem(store, user, i.knowledgeId)).length,
    },
  };
}

const INTERVALS = [30, 60, 90, 180];
export function updateOrg(user: User, input: { name?: string; settings?: Partial<OrgSettings> }) {
  requireRole(user, ['Admin'], 'change workspace settings');
  return mutate((store) => {
    const org = store.orgs.find((o) => o.id === user.orgId)!;
    const changes: string[] = [];
    if (input.name !== undefined) {
      const name = String(input.name).trim();
      if (name.length < 2 || name.length > 80) throw new HttpError(422, 'Organization name must be 2-80 characters.');
      if (name !== org.name) changes.push(`renamed to ${name}`);
      org.name = name;
    }
    const s = input.settings ?? {};
    const next: Partial<OrgSettings> = { ...(org.settings ?? {}) };
    if (s.reviewIntervalDays !== undefined) {
      if (!INTERVALS.includes(Number(s.reviewIntervalDays))) throw new HttpError(422, 'Review interval must be 30, 60, 90 or 180 days.');
      next.reviewIntervalDays = Number(s.reviewIntervalDays) as OrgSettings['reviewIntervalDays'];
    }
    for (const key of ['showCitations', 'allowResume', 'requireReviewNote'] as const) {
      if (s[key] !== undefined) next[key] = Boolean(s[key]);
    }
    if (s.defaultInterviewMode !== undefined) {
      if (!['text', 'voice'].includes(String(s.defaultInterviewMode))) throw new HttpError(422, 'Interview mode must be text or voice.');
      next.defaultInterviewMode = s.defaultInterviewMode;
    }
    for (const key of Object.keys(DEFAULT_ORG_SETTINGS) as (keyof OrgSettings)[]) {
      if (next[key] !== undefined && next[key] !== orgSettings(org)[key]) changes.push(`${key} → ${String(next[key])}`);
    }
    org.settings = next;
    if (changes.length) audit(store, user.orgId, user.id, 'Settings updated', `${user.name}: ${changes.join(', ')}`, 'violet');
    return getOrgFrom(store, org.id);
  });
}

function getOrgFrom(store: StoreShape, orgId: string) {
  const org = store.orgs.find((o) => o.id === orgId)!;
  return { org: { id: org.id, name: org.name, plan: org.plan }, settings: orgSettings(org) };
}

const settingsFor = (store: StoreShape, orgId: string) => orgSettings(store.orgs.find((o) => o.id === orgId));

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
export function validateAccount(input: { name?: string; email?: string; password?: string }) {
  const name = String(input.name ?? '').trim();
  const email = String(input.email ?? '').trim().toLowerCase();
  const password = String(input.password ?? '');
  if (name.length < 2) throw new HttpError(422, 'Enter your full name.');
  if (!EMAIL_RE.test(email)) throw new HttpError(422, 'Enter a valid email address.');
  if (password.length < 8) throw new HttpError(422, 'Password must be at least 8 characters.');
  return { name, email, password };
}

export function login(input: { email?: string; password?: string }) {
  const email = String(input.email ?? '').trim().toLowerCase();
  const user = db().users.find((u) => u.email.toLowerCase() === email);
  if (!user || !verifyPassword(String(input.password ?? ''), user.passwordHash)) {
    throw new HttpError(401, 'Incorrect email or password.');
  }
  return user;
}

/** Creates a new organization with the person as its Admin, once the email address is confirmed (see signup.ts). */
export function createWorkspace(pending: PendingSignupRecord) {
  return mutate((store) => {
    if (store.users.some((u) => u.email.toLowerCase() === pending.email)) throw new HttpError(409, 'An account with this email already exists.');
    const org = { id: newId('org'), name: pending.organization, plan: 'Trial' };
    const user: User = { id: newId('u'), orgId: org.id, name: pending.name, email: pending.email, role: 'Admin', team: 'Administration', passwordHash: pending.passwordHash };
    store.orgs.push(org);
    store.users.push(user);
    store.pendingSignups = (store.pendingSignups ?? []).filter((p) => p.email !== pending.email);
    audit(store, org.id, user.id, 'Organization created', `${user.name} created ${org.name}`, 'success');
    return user;
  });
}

/** Admins add teammates to their own organization with an initial password. */
export function addUser(user: User, input: { name?: string; email?: string; password?: string; role?: Role; team?: string }) {
  requireRole(user, ['Admin'], 'add people');
  const { name, email, password } = validateAccount(input);
  if (db().users.some((u) => u.email.toLowerCase() === email)) throw new HttpError(409, 'An account with this email already exists.');
  const role = (['Admin', 'Manager', 'Reviewer', 'Employee', 'Successor', 'HR'] as Role[]).includes(input.role as Role) ? (input.role as Role) : 'Employee';
  return mutate((store) => {
    const u: User = { id: newId('u'), orgId: user.orgId, name, email, role, team: String(input.team ?? '').trim() || 'General', passwordHash: hashPassword(password) };
    store.users.push(u);
    audit(store, user.orgId, user.id, 'Teammate added', `${name} joined as ${role}`, 'violet');
    return { id: u.id, name: u.name, email: u.email, role: u.role, team: u.team };
  });
}

export function removeUser(user: User, targetId: string) {
  requireRole(user, ['Admin'], 'remove people');
  if (targetId === user.id) throw new HttpError(422, 'You cannot remove yourself.');
  return mutate((store) => {
    const idx = store.users.findIndex((u) => u.id === targetId && u.orgId === user.orgId);
    if (idx < 0) throw new HttpError(404, 'User not found');
    const target = store.users[idx];
    if (target.role === 'Admin' && store.users.filter((u) => u.orgId === user.orgId && u.role === 'Admin').length <= 1) {
      throw new HttpError(422, 'The organization needs at least one Admin.');
    }
    store.users.splice(idx, 1);
    audit(store, user.orgId, user.id, 'Person removed', `${target.name} was removed from the workspace`, 'critical');
    return { ok: true };
  });
}

export function listUsers(user: User) {
  const store = db();
  return store.users
    .filter((u) => u.orgId === user.orgId)
    .map((u) => ({
      id: u.id, orgId: u.orgId, name: u.name, email: u.email, role: u.role, team: u.team,
      ownedItems: visibleKnowledge(user).filter((k) => k.ownerId === u.id).length,
    }));
}

export function setUserRole(user: User, targetId: string, role: Role) {
  requireRole(user, ['Admin'], 'change roles');
  return mutate((store) => {
    const target = store.users.find((u) => u.id === targetId && u.orgId === user.orgId);
    if (!target) throw new HttpError(404, 'User not found');
    if (!(['Admin', 'Manager', 'Reviewer', 'Employee', 'Successor', 'HR'] as Role[]).includes(role)) throw new HttpError(422, 'Unknown role.');
    if (target.role === 'Admin' && role !== 'Admin' && store.users.filter((u) => u.orgId === user.orgId && u.role === 'Admin').length <= 1) {
      throw new HttpError(422, 'The organization needs at least one Admin.');
    }
    target.role = role;
    audit(store, user.orgId, user.id, 'Role changed', `${target.name} is now ${role}`, 'violet');
    return { id: target.id, name: target.name, email: target.email, role: target.role, team: target.team };
  });
}

// ---------------------------------------------------------------- knowledge

export function listKnowledge(user: User, query?: string, status?: string) {
  const store = db();
  const q = query?.toLowerCase();
  return visibleKnowledge(user)
    .filter((k) => (status && status !== 'All' ? k.status === status : !['Rejected', 'Archived'].includes(k.status)))
    .filter((k) => !q || `${k.title} ${k.area} ${nameOf(store, k.ownerId)} ${k.description}`.toLowerCase().includes(q))
    .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt))
    .map((k) => serializeKnowledge(store, user, k));
}

export function getKnowledge(user: User, id: string) {
  const k = visibleKnowledge(user).find((x) => x.id === id);
  if (!k) throw new HttpError(404, 'Knowledge item not found');
  return serializeKnowledge(db(), user, k);
}

type Decision = 'approve' | 'reject' | 'request_changes' | 'edit' | 'mark_outdated' | 'submit' | 'archive' | 'restore';

export function reviewKnowledge(
  user: User,
  id: string,
  input: { decision: Decision; note?: string; title?: string; description?: string; steps?: string[]; exceptions?: string[] }
) {
  return mutate((store) => {
    const k = store.knowledge.find((x) => x.id === id && x.orgId === user.orgId);
    if (!k || !canSeeRestricted(user, k)) throw new HttpError(404, 'Knowledge item not found');
    const now = new Date().toISOString();

    if (input.decision === 'edit') {
      if (k.ownerId !== user.id) requireRole(user, REVIEWERS, 'edit knowledge owned by someone else');
      if (input.title !== undefined) k.title = String(input.title).trim() || k.title;
      if (input.description !== undefined) {
        const d = String(input.description).trim();
        if (d.length < 20) throw new HttpError(422, 'Description must be at least 20 characters.');
        k.description = d;
      }
      if (Array.isArray(input.steps)) k.steps = input.steps.map(String).filter(Boolean);
      if (Array.isArray(input.exceptions)) k.exceptions = input.exceptions.map(String).filter(Boolean);
      k.versions.push({ version: k.versions.length + 1, description: k.description, steps: k.steps, exceptions: k.exceptions, contacts: k.contacts, editedBy: user.id, at: now });
      // Editing verified content sends it back through review.
      if (k.status === 'Verified') k.status = 'Review';
      k.updatedAt = now;
      audit(store, user.orgId, user.id, 'Knowledge edited', `${user.name} edited {0} (v${k.versions.length})`, 'info', [itemRef(k)]);
      return serializeKnowledge(store, user, k);
    }

    if (input.decision === 'submit') {
      if (k.ownerId !== user.id) requireRole(user, REVIEWERS, 'submit this item');
      if (!['Draft', 'Outdated'].includes(k.status)) throw new HttpError(409, `Cannot submit an item in ${k.status}.`);
      k.status = 'Review';
      k.updatedAt = now;
      audit(store, user.orgId, user.id, 'Submitted for review', '{0} entered the review queue', 'info', [itemRef(k)]);
      return serializeKnowledge(store, user, k);
    }

    requireRole(user, REVIEWERS, 'review knowledge');
    if (input.decision === 'archive') {
      if (k.status === 'Archived') throw new HttpError(409, 'Item is already archived.');
      k.status = 'Archived';
      k.updatedAt = now;
      audit(store, user.orgId, user.id, 'Knowledge archived', `{0} was archived by ${user.name}`, 'info', [itemRef(k)]);
      return serializeKnowledge(store, user, k);
    }
    if (input.decision === 'restore') {
      if (k.status !== 'Archived' && k.status !== 'Rejected') throw new HttpError(409, 'Only archived or rejected items can be restored.');
      k.status = 'Draft';
      k.updatedAt = now;
      audit(store, user.orgId, user.id, 'Knowledge restored', '{0} was restored to Draft', 'info', [itemRef(k)]);
      return serializeKnowledge(store, user, k);
    }
    if (input.decision === 'mark_outdated') {
      if (k.status !== 'Verified') throw new HttpError(409, 'Only verified items can be marked outdated.');
      k.status = 'Outdated';
      k.updatedAt = now;
      audit(store, user.orgId, user.id, 'Marked outdated', '{0} needs re-verification', 'critical', [itemRef(k)]);
      return serializeKnowledge(store, user, k);
    }
    if (k.status !== 'Review' && k.status !== 'Draft' && k.status !== 'Outdated') {
      throw new HttpError(409, `Item is ${k.status}; only Draft, Review or Outdated items can be reviewed.`);
    }
    if (k.ownerId === user.id) throw new HttpError(403, 'You cannot verify knowledge you own. Another reviewer must approve it.');

    if (input.decision === 'approve') {
      if (!k.steps.length && k.description.length < 40) throw new HttpError(422, 'Item lacks enough content to verify.');
      k.status = 'Verified';
      k.verifiedAt = now;
      k.verifiedBy = user.id;
      k.reviewDate = new Date(Date.now() + settingsFor(store, user.orgId).reviewIntervalDays * DAY).toISOString();
      audit(store, user.orgId, user.id, 'Knowledge approved', `{0} was verified by ${user.name}`, 'success', [itemRef(k)]);
    } else if ((input.decision === 'reject' || input.decision === 'request_changes') && settingsFor(store, user.orgId).requireReviewNote && !input.note?.trim()) {
      throw new HttpError(422, 'Your workspace requires a note when rejecting or requesting changes.');
    } else if (input.decision === 'reject') {
      k.status = 'Rejected';
      audit(store, user.orgId, user.id, 'Knowledge rejected', '{0} was rejected{1}', 'critical', [itemRef(k), itemRef(k, input.note ? `: ${input.note}` : '', '')]);
    } else if (input.decision === 'request_changes') {
      k.status = 'Draft';
      audit(store, user.orgId, user.id, 'Changes requested', `${user.name} asked for changes on {0}`, 'violet', [itemRef(k)]);
    } else {
      throw new HttpError(400, 'Unknown decision');
    }
    k.reviewNote = input.note || undefined;
    k.updatedAt = now;
    return serializeKnowledge(store, user, k);
  });
}

// ---------------------------------------------------------------- risk engine

export interface RiskView {
  id: string; title: string; owner: string; ownerId: string; level: string; score: number; area: string; summary: string;
  factors: { expertise: number; documentation: number; freshness: number; backup: number };
  reasons: string[]; itemCount: number; experts: string[];
}

/** Risk per area, worked out from the items this person may see. */
export function computeRisks(user: User): RiskView[] {
  const store = db();
  const items = visibleKnowledge(user).filter((k) => !['Archived', 'Rejected'].includes(k.status));
  const transfers = store.transfers.filter((t) => t.orgId === user.orgId);
  const areas = Array.from(new Set(items.map((k) => k.area)));

  return areas
    .map((area) => {
      const inArea = items.filter((k) => k.area === area);
      const byOwner = new Map<string, number>();
      inArea.forEach((k) => byOwner.set(k.ownerId, (byOwner.get(k.ownerId) ?? 0) + 1));
      const [topOwner, topCount] = [...byOwner.entries()].sort((a, b) => b[1] - a[1])[0];
      const verifiedSuccessors = transfers.filter((t) => t.area === area && t.status === 'Verified').map((t) => t.successorId);
      const activeTransfer = transfers.find((t) => t.area === area && t.status !== 'Verified');
      const experts = new Set([...byOwner.keys(), ...verifiedSuccessors]);

      const expertise = Math.round((topCount / inArea.length) * 100);
      const documentation = Math.round(100 - inArea.reduce((s, k) => s + k.coverage, 0) / inArea.length);
      const freshness = Math.round(
        inArea.reduce((s, k) => {
          if (k.status === 'Outdated') return s + 100;
          const ref = k.verifiedAt ?? k.updatedAt;
          return s + Math.min(100, ((Date.now() - new Date(ref).getTime()) / DAY / 90) * 100);
        }, 0) / inArea.length
      );
      let backup = experts.size <= 1 ? 100 : experts.size === 2 ? 45 : 15;
      if (activeTransfer && experts.size <= 1) backup -= 20;

      const score = Math.round(expertise * 0.3 + documentation * 0.2 + freshness * 0.2 + backup * 0.3);
      const level = score >= 70 ? 'Critical' : score >= 55 ? 'High' : score >= 35 ? 'Medium' : 'Low';
      const ownerName = nameOf(store, topOwner);

      const reasons: string[] = [];
      if (expertise >= 60) reasons.push(`${ownerName} owns ${topCount} of ${inArea.length} items (${expertise}%) in this area.`);
      if (experts.size <= 1) reasons.push('No second expert or verified successor exists.');
      if (activeTransfer) reasons.push(`Transfer "${activeTransfer.title}" is ${planFor(store, user, activeTransfer).status.toLowerCase()} — risk drops when it is verified.`);
      if (documentation >= 30) reasons.push(`Average documentation coverage is only ${100 - documentation}%.`);
      const stale = inArea.filter((k) => k.status === 'Outdated' || (k.verifiedAt && Date.now() - new Date(k.verifiedAt).getTime() > 60 * DAY));
      if (stale.length) reasons.push(`${stale.length} item(s) are outdated or not re-verified in 60+ days.`);
      const gaps = inArea.reduce((s, k) => s + k.gaps.length, 0);
      if (gaps) reasons.push(`${gaps} open knowledge gap(s) were detected in interviews.`);
      if (!reasons.length) reasons.push('Knowledge is spread across experts, documented and fresh.');

      return {
        id: `risk-${area.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`,
        title: `${area} ${level === 'Low' ? 'is resilient' : expertise >= 60 ? 'knowledge concentration' : 'continuity gaps'}`,
        owner: ownerName,
        ownerId: topOwner,
        level,
        score,
        area,
        summary: reasons[0],
        factors: { expertise, documentation, freshness, backup: Math.max(0, backup) },
        reasons,
        itemCount: inArea.length,
        experts: [...experts].map((id) => nameOf(store, id)),
      };
    })
    .sort((a, b) => b.score - a.score);
}

// ---------------------------------------------------------------- transfers

type Task = TransferRecord['tasks'][number];

/** The item a task quotes. The wording of one without a reference was written by an older version: unknown, so hidden. */
const itemBehind = (task: Task) => task.knowledgeId ?? (/^(Study and explain |Close gap: )/.test(task.title) ? '?' : undefined);

/** False for a task about an item this person may not see. */
function mayKnowTask(store: StoreShape, user: User, task: Task) {
  const id = itemBehind(task);
  if (!id || REVIEWERS.includes(user.role)) return true;
  const k = store.knowledge.find((x) => x.id === id && x.orgId === user.orgId);
  return Boolean(k) && canSeeRestricted(user, k!);
}

const statusFrom = (tasks: Task[]) =>
  tasks.length && tasks.every((x) => x.status === 'Completed') ? 'Ready for verification' as const
    : tasks.some((x) => x.status !== 'Pending') ? 'In Progress' as const : 'Planned' as const;

/** Tasks and status as this person may see them. "In Progress" with every visible task done would reveal the others. */
export function planFor(store: StoreShape, user: User, t: TransferRecord) {
  const tasks = t.tasks.filter((x) => mayKnowTask(store, user, x));
  return { tasks, status: tasks.length < t.tasks.length && t.status !== 'Verified' ? statusFrom(tasks) : t.status };
}

function serializeTransfer(store: StoreShape, user: User, t: TransferRecord) {
  const { tasks, status } = planFor(store, user, t);
  const done = tasks.filter((x) => x.status === 'Completed').length;
  // Whoever sees a task the successor is not shown needs to know, because the successor will not do it.
  const successor = store.users.find((u) => u.id === t.successorId);
  const unseen = new Set(successor ? tasks.filter((x) => !mayKnowTask(store, successor, x)).map((x) => x.id) : []);
  return {
    id: t.id,
    title: t.title,
    area: t.area,
    owner: nameOf(store, t.ownerId),
    ownerId: t.ownerId,
    successor: nameOf(store, t.successorId),
    successorId: t.successorId,
    status,
    progress: tasks.length ? Math.round((done / tasks.length) * 100) : 0,
    due: fmtDate(t.due),
    taskCount: tasks.length,
    completedTasks: done,
    tasks: tasks.map(({ knowledgeId: _reference, ...task }) => ({
      ...task, ...(unseen.has(task.id) ? { hiddenFromSuccessor: true } : {}),
    })),
    readinessNote: t.readinessNote ?? null,
    verifiedBy: t.verifiedBy ? nameOf(store, t.verifiedBy) : null,
  };
}

export function listTransfers(user: User) {
  const store = db();
  return store.transfers
    .filter((t) => t.orgId === user.orgId)
    .sort((a, b) => b.createdAt.localeCompare(a.createdAt))
    .map((t) => serializeTransfer(store, user, t));
}

/** Restricted items are counted apart: if they used up places, others would notice that ordinary items are missing. */
function pick(items: KnowledgeRecord[], limit: number) {
  const left = { restricted: limit, ordinary: limit };
  return items.filter((k) => left[k.confidentiality === 'Restricted' ? 'restricted' : 'ordinary']-- > 0);
}

export function createTransfer(
  user: User,
  input: { title?: string; successor?: string; successorId?: string; ownerId?: string; area?: string; dueDays?: number }
) {
  requireRole(user, PLANNERS, 'create transfer plans');
  return mutate((store) => {
    const orgUsers = store.users.filter((u) => u.orgId === user.orgId);
    const successor = orgUsers.find((u) => u.id === input.successorId) ??
      orgUsers.find((u) => u.name.toLowerCase() === String(input.successor ?? '').trim().toLowerCase());
    if (!successor) throw new HttpError(422, 'Successor must be a user in your organization.');
    const owner = orgUsers.find((u) => u.id === input.ownerId);
    const area = input.area || (owner && visibleKnowledge(user).find((k) => k.ownerId === owner.id)?.area) || 'General';
    const ownerId = owner?.id ?? computeRisks(user).find((r) => r.area === area)?.ownerId ?? user.id;
    if (ownerId === successor.id) throw new HttpError(422, 'Owner and successor must be different people.');
    const title = String(input.title ?? '').trim() || `${area} continuity`;

    const areaItems = store.knowledge.filter((k) => k.orgId === user.orgId && k.area === area && k.status !== 'Rejected');
    const tasks = [
      { id: newId('tt'), title: `Kick-off: ${nameOf(store, ownerId)} walks ${successor.name} through ${area}`, status: 'Pending' as const },
      ...pick(areaItems, 4).map((k) => ({ id: newId('tt'), title: `Study and explain "${k.title}"`, status: 'Pending' as const, knowledgeId: k.id })),
      ...pick(areaItems.filter((k) => k.gaps.length), 2).map((k) => ({ id: newId('tt'), title: `Close gap: ${k.gaps[0]}`, status: 'Pending' as const, knowledgeId: k.id })),
      { id: newId('tt'), title: `${successor.name} runs a supervised dry-run with evidence`, status: 'Pending' as const },
    ];

    const t: TransferRecord = {
      id: newId('t'), orgId: user.orgId, title, area, ownerId, successorId: successor.id, status: 'Planned',
      due: new Date(Date.now() + (input.dueDays ?? 30) * DAY).toISOString(), tasks, createdAt: new Date().toISOString(),
    };
    store.transfers.push(t);
    audit(store, user.orgId, user.id, 'Transfer planned', `${successor.name} assigned as successor for ${area}`, 'violet');
    return serializeTransfer(store, user, t);
  });
}

export function updateTransferTask(user: User, transferId: string, taskId: string, status: 'Pending' | 'In Progress' | 'Completed', evidence?: string) {
  return mutate((store) => {
    const t = store.transfers.find((x) => x.id === transferId && x.orgId === user.orgId);
    if (!t) throw new HttpError(404, 'Transfer not found');
    if (![t.successorId, t.ownerId].includes(user.id)) requireRole(user, PLANNERS, 'update tasks on this transfer');
    if (t.status === 'Verified') throw new HttpError(409, 'Transfer is already verified.');
    const task = t.tasks.find((x) => x.id === taskId);
    if (!task || !mayKnowTask(store, user, task)) throw new HttpError(404, 'Task not found');
    if (!['Pending', 'In Progress', 'Completed'].includes(status)) throw new HttpError(400, 'Invalid status');
    task.status = status;
    if (evidence) task.evidence = evidence;
    t.status = statusFrom(t.tasks);
    if (status === 'Completed') {
      const id = itemBehind(task);
      const ref = itemRef({ id: id ?? '', title: '' }, task.title, 'a task about a restricted item');
      audit(store, user.orgId, user.id, 'Transfer task completed', `${user.name}: ${id ? '{0}' : task.title}`, 'info', id ? [ref] : []);
    }
    return serializeTransfer(store, user, t);
  });
}

export function verifyTransfer(user: User, transferId: string, note: string) {
  requireRole(user, REVIEWERS, 'verify successor readiness');
  return mutate((store) => {
    const t = store.transfers.find((x) => x.id === transferId && x.orgId === user.orgId);
    if (!t) throw new HttpError(404, 'Transfer not found');
    if (t.successorId === user.id) {
      throw new HttpError(403, 'You cannot verify your own readiness. Another Reviewer, Manager or Admin must do it.');
    }
    if (t.status === 'Verified') throw new HttpError(409, 'Transfer is already verified.');
    if (t.tasks.some((x) => x.status !== 'Completed')) throw new HttpError(409, 'All tasks must be completed before readiness can be verified.');
    if (!note?.trim()) throw new HttpError(422, 'Describe the evidence of readiness.');
    t.status = 'Verified';
    t.readinessNote = note.trim();
    t.verifiedBy = user.id;
    audit(store, user.orgId, user.id, 'Successor verified', `${nameOf(store, t.successorId)} is verified ready for ${t.area}. Approved by ${user.name}`, 'success');
    return serializeTransfer(store, user, t);
  });
}

// ---------------------------------------------------------------- interviews

function serializeInterview(i: InterviewRecord) {
  const covered = Object.values(i.coverage).filter(Boolean).length;
  // A question is pending only while the latest message is the assistant's.
  const tail = i.messages[i.messages.length - 1];
  const last = tail?.role === 'assistant' ? tail : null;
  return {
    id: i.id, area: i.area, topic: i.topic, mode: i.mode, status: i.status,
    progress: Math.round((covered / SLOTS.length) * 100),
    coverage: SLOTS.map((s) => ({ slot: s.key, label: s.label, covered: !!i.coverage[s.key] })),
    messages: i.messages,
    currentQuestion: i.status === 'In Progress' ? last : null,
    knowledgeId: i.knowledgeId ?? null,
    provider: i.provider,
    updatedAt: relative(i.updatedAt),
  };
}

export function listInterviews(user: User) {
  return db().interviews
    .filter((i) => i.orgId === user.orgId && (i.userId === user.id || REVIEWERS.includes(user.role)))
    .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt))
    .map(serializeInterview);
}

export function getInterview(user: User, id: string) {
  const i = db().interviews.find((x) => x.id === id && x.orgId === user.orgId);
  if (!i || (i.userId !== user.id && !REVIEWERS.includes(user.role))) throw new HttpError(404, 'Interview not found');
  return serializeInterview(i);
}

export function createInterview(user: User, input: { area?: string; topic?: string; mode?: string }) {
  const area = String(input.area ?? '').trim();
  if (!area) throw new HttpError(422, 'Choose a knowledge area.');
  const topic = String(input.topic ?? '').trim() || area;
  return mutate((store) => {
    const now = new Date().toISOString();
    const iid = newId('i');
    const first = openingQuestion(topic, iid);
    const i: InterviewRecord = {
      id: iid, orgId: user.orgId, userId: user.id, area, topic,
      mode: input.mode === 'voice' ? 'voice' : 'text', status: 'In Progress',
      messages: [{ role: 'assistant', slot: first.slot, text: first.text, at: now }],
      coverage: {}, askedSlots: [first.slot], provider: INTERVIEW_PROVIDER, createdAt: now, updatedAt: now,
    };
    store.interviews.push(i);
    audit(store, user.orgId, user.id, 'Interview started', `${user.name} started capturing {0}`, 'violet', [{ kind: 'interview', id: iid, text: topic, hidden: 'a restricted topic' }]);
    return serializeInterview(i);
  });
}

export function answerInterview(user: User, id: string, answer: string) {
  const text = String(answer ?? '').trim();
  if (!text) throw new HttpError(422, 'Answer cannot be empty.');
  if (text.length > 5000) throw new HttpError(422, 'Answer is too long (5000 characters max).');
  return mutate((store) => {
    const i = store.interviews.find((x) => x.id === id && x.orgId === user.orgId && x.userId === user.id);
    if (!i) throw new HttpError(404, 'Interview not found');
    if (i.status !== 'In Progress') throw new HttpError(409, 'Interview is already completed.');
    if (i.messages[i.messages.length - 1]?.role !== 'assistant') throw new HttpError(409, 'All topics are covered. Finish the interview to generate the document.');
    const now = new Date().toISOString();
    const asked = [...i.messages].reverse().find((m) => m.role === 'assistant')?.slot ?? 'overview';
    i.messages.push({ role: 'user', slot: asked, text, at: now });
    for (const slot of scoreAnswer(asked, text)) i.coverage[slot] = true;
    const next = nextQuestion(i, asked, text);
    if (next) {
      i.messages.push({ role: 'assistant', slot: next.slot, text: next.text, at: now });
      i.askedSlots.push(next.slot);
    }
    i.updatedAt = now;
    return serializeInterview(i);
  });
}

export function completeInterview(user: User, id: string) {
  return mutate((store) => {
    const i = store.interviews.find((x) => x.id === id && x.orgId === user.orgId && x.userId === user.id);
    if (!i) throw new HttpError(404, 'Interview not found');
    if (i.status === 'Completed') return { interview: serializeInterview(i), knowledge: i.knowledgeId ? serializeKnowledge(store, user, store.knowledge.find((k) => k.id === i.knowledgeId)!) : null };
    if (!i.messages.some((m) => m.role === 'user')) throw new HttpError(422, 'Answer at least one question first.');
    const extracted = extractKnowledge(i);
    const now = new Date().toISOString();
    const k: KnowledgeRecord = {
      id: newId('k'), orgId: user.orgId, title: extracted.title, type: extracted.type, area: i.area, ownerId: user.id,
      status: 'Review', confidentiality: 'Internal', coverage: extracted.coverage, description: extracted.description,
      steps: extracted.steps, exceptions: extracted.exceptions, contacts: extracted.contacts, gaps: extracted.gaps,
      source: `Interview with ${user.name}`, sourceInterviewId: i.id, createdAt: now, updatedAt: now,
      reviewDate: new Date(Date.now() + 7 * DAY).toISOString(), verifiedAt: null, verifiedBy: null,
      versions: [{ version: 1, description: extracted.description, steps: extracted.steps, exceptions: extracted.exceptions, contacts: extracted.contacts, editedBy: user.id, at: now }],
    };
    store.knowledge.push(k);
    i.status = 'Completed';
    i.knowledgeId = k.id;
    i.updatedAt = now;
    audit(store, user.orgId, user.id, 'New interview completed', `${user.name} captured {0} — awaiting review`, 'violet', [itemRef(k)]);
    return { interview: serializeInterview(i), knowledge: serializeKnowledge(store, user, k) };
  });
}

// ---------------------------------------------------------------- documents

function serializeDocument(store: StoreShape, user: User, d: DocumentRecord) {
  const linked = (d.linkedKnowledgeIds ?? [])
    .map((id) => store.knowledge.find((k) => k.id === id && k.orgId === d.orgId))
    .filter((k): k is KnowledgeRecord => Boolean(k) && canSeeRestricted(user, k!));
  return {
    id: d.id, name: d.name, type: d.type, status: d.status, area: d.area,
    size: d.sizeBytes > 1_000_000 ? `${(d.sizeBytes / 1_048_576).toFixed(1)} MB` : `${Math.max(1, Math.round(d.sizeBytes / 1024))} KB`,
    updatedAt: relative(d.updatedAt), linkedItems: linked.length, preview: d.text.slice(0, 240),
    uploadedBy: nameOf(store, d.uploadedBy), uploadedById: d.uploadedBy,
    words: d.text.trim() ? d.text.trim().split(/\s+/).length : 0,
    linked: linked.map((k) => ({ id: k.id, title: k.title, status: k.status, ownerId: k.ownerId })),
  };
}

export function listDocuments(user: User) {
  const store = db();
  return store.documents
    .filter((d) => d.orgId === user.orgId && canSeeDocument(store, user, d))
    .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt))
    .map((d) => serializeDocument(store, user, d));
}

function findDoc(store: StoreShape, user: User, id: string) {
  const d = store.documents.find((x) => x.id === id && x.orgId === user.orgId);
  if (!d || !canSeeDocument(store, user, d)) throw new HttpError(404, 'Document not found');
  return d;
}

/** Full document, including extracted text (capped for the preview). */
export function getDocument(user: User, id: string) {
  const store = db();
  const d = findDoc(store, user, id);
  return { ...serializeDocument(store, user, d), text: d.text.slice(0, 50_000), truncated: d.text.length > 50_000 };
}

/** Evidence is part of a knowledge item: only its owner, or a Reviewer, Manager or Admin, may change it. */
function itemForEvidence(store: StoreShape, user: User, id: string) {
  const k = store.knowledge.find((x) => x.id === id && x.orgId === user.orgId);
  if (!k || !canSeeRestricted(user, k)) throw new HttpError(404, 'Knowledge item not found');
  if (k.ownerId !== user.id) requireRole(user, REVIEWERS, 'change the evidence of knowledge owned by someone else');
  return k;
}

const supportsItemsOfOthers = (store: StoreShape, user: User, d: DocumentRecord) =>
  store.knowledge.some((k) => (d.linkedKnowledgeIds ?? []).includes(k.id) && k.ownerId !== user.id);

export function updateDocumentLinks(user: User, id: string, input: { link?: string; unlink?: string; area?: string }) {
  return mutate((store) => {
    const d = findDoc(store, user, id);
    d.linkedKnowledgeIds ??= [];
    if (input.link) {
      const k = itemForEvidence(store, user, input.link);
      if (k.confidentiality === 'Restricted' && (d.uploadedBy !== user.id || supportsItemsOfOthers(store, user, d))) {
        requireRole(user, REVIEWERS, 'attach this document to a Restricted item, which hides it from colleagues who use it');
      }
      if (!d.linkedKnowledgeIds.includes(k.id)) {
        d.linkedKnowledgeIds.push(k.id);
        audit(store, user.orgId, user.id, 'Evidence linked', '{0} now supports {1}', 'info', [documentRef(d), itemRef(k)]);
      }
    }
    if (input.unlink) {
      const k = itemForEvidence(store, user, input.unlink);
      const before = d.linkedKnowledgeIds.length;
      d.linkedKnowledgeIds = d.linkedKnowledgeIds.filter((x) => x !== k.id);
      if (d.linkedKnowledgeIds.length !== before) audit(store, user.orgId, user.id, 'Evidence unlinked', '{0} was unlinked from {1}', 'info', [documentRef(d), itemRef(k)]);
    }
    if (input.area !== undefined && d.uploadedBy !== user.id) requireRole(user, REVIEWERS, 'change the area of a document uploaded by someone else');
    if (input.area !== undefined) d.area = String(input.area).trim().slice(0, 80) || 'General';
    if (input.link || input.unlink || input.area !== undefined) d.updatedAt = new Date().toISOString();
    return serializeDocument(store, user, d);
  });
}

export function deleteDocument(user: User, id: string) {
  return mutate((store) => {
    const d = findDoc(store, user, id);
    if (d.uploadedBy !== user.id) requireRole(user, ['Admin', 'Manager'], 'delete documents uploaded by someone else');
    else if (supportsItemsOfOthers(store, user, d)) requireRole(user, REVIEWERS, 'delete a document that is evidence for knowledge owned by someone else');
    store.documents = store.documents.filter((x) => x.id !== d.id);
    audit(store, user.orgId, user.id, 'Document deleted', `{0} was deleted by ${user.name}`, 'critical', [documentRef(d)]);
    return { ok: true };
  });
}

const ALLOWED_TYPES = ['PDF', 'DOCX', 'TXT', 'MD'];
export function addDocument(user: User, input: { name?: string; text?: string; base64?: string; sizeBytes?: number; area?: string; knowledgeId?: string }) {
  const name = String(input.name ?? '').trim();
  const type = name.split('.').pop()?.toUpperCase() ?? '';
  if (!name || !ALLOWED_TYPES.includes(type)) throw new HttpError(422, `Supported files: ${ALLOWED_TYPES.join(', ')}.`);
  const size = Number(input.sizeBytes ?? 0);
  if (size > 20 * 1_048_576) throw new HttpError(413, 'Files must be under 20 MB.');
  const text = input.base64 ? extractText(name, String(input.base64)) : String(input.text ?? '');
  return mutate((store) => {
    const d: DocumentRecord = {
      id: newId('d'), orgId: user.orgId, name, type,
      status: text.trim().length > 0 ? 'Indexed' : 'Failed',
      sizeBytes: size || text.length, area: String(input.area ?? 'General'), text: text.slice(0, 200_000),
      uploadedBy: user.id, updatedAt: new Date().toISOString(),
      linkedKnowledgeIds: [],
    };
    if (input.knowledgeId) d.linkedKnowledgeIds!.push(itemForEvidence(store, user, input.knowledgeId).id);
    store.documents.push(d);
    audit(store, user.orgId, user.id, 'Document uploaded', `{0} ${d.status === 'Indexed' ? 'was indexed' : 'could not be parsed'}`, d.status === 'Indexed' ? 'info' : 'critical', [documentRef(d)]);
    return serializeDocument(store, user, d);
  });
}

// ---------------------------------------------------------------- RAG assistant

const STOP = new Set('a an the and or of to in on for is are was be how do does what who when where why which with i we you it this that my our me can should from at by as if'.split(' '));
const tokens = (s: string) => s.toLowerCase().replace(/[^a-z0-9$ ]+/g, ' ').split(/\s+/).filter((t) => t.length > 1 && !STOP.has(t)).map((t) => t.replace(/(ing|ed|es|s)$/, ''));

export function ask(user: User, question: string) {
  const q = String(question ?? '').trim();
  if (!q) throw new HttpError(422, 'Ask a question.');
  const store = db();
  const terms = Array.from(new Set(tokens(q)));
  // Authorization happens BEFORE retrieval: only tenant-visible, verified items are candidates.
  const candidates = visibleKnowledge(user).filter((k) => k.status === 'Verified');
  const docs = store.documents.filter((d) => d.orgId === user.orgId && d.status === 'Indexed' && canSeeDocument(store, user, d));

  const scored = candidates
    .map((k) => {
      const title = tokens(k.title), area = tokens(k.area);
      const body = tokens([k.description, ...k.steps, ...k.exceptions, ...k.contacts].join(' '));
      let score = 0;
      const matched = new Set<string>();
      for (const t of terms) {
        const hit = title.filter((x) => x === t).length * 3 + area.filter((x) => x === t).length * 2 + body.filter((x) => x === t).length;
        if (hit) matched.add(t);
        score += hit;
      }
      return { k, score: score * (matched.size / Math.max(1, terms.length)), matched };
    })
    .filter((r) => r.matched.size >= Math.min(2, terms.length) && r.score >= 1.5)
    .sort((a, b) => b.score - a.score)
    .slice(0, 3);

  audit(store, user.orgId, user.id, 'Assistant query', `${user.name} asked{0}`, 'info', [{ kind: 'person', id: user.id, text: `: ${q.slice(0, 80)}`, hidden: ' a question' }]);

  if (!scored.length) {
    return {
      answer: 'I could not find verified knowledge that answers this. I only answer from approved organizational memory, so I will not guess. Consider capturing this through an interview or asking the likely owner.',
      confidence: 'Insufficient evidence',
      sources: [] as string[],
      citations: [] as unknown[],
      provider: 'bb-retrieval v1 (lexical, permission-aware)',
    };
  }

  const top = scored[0].k;
  const parts = [`${top.description}`];
  if (top.steps.length) parts.push(`Steps: ${top.steps.map((s, n) => `(${n + 1}) ${s}`).join(' ')} [1]`);
  if (top.exceptions.length) parts.push(`Exceptions: ${top.exceptions.join('; ')} [1]`);
  if (top.contacts.length) parts.push(`Contacts: ${top.contacts.join(', ')}.`);
  scored.slice(1).forEach((r, n) => parts.push(`Related: ${r.k.title} — ${r.k.description} [${n + 2}]`));
  const ownerName = nameOf(store, top.ownerId);
  parts.push(`Owner: ${ownerName}. Last verified ${fmtDate(top.verifiedAt)}.`);

  const topIds = new Set(scored.map((r) => r.k.id));
  const linkedDocs = docs.filter((d) => (d.linkedKnowledgeIds ?? []).some((id) => topIds.has(id)));
  const matchedDocs = docs.filter((d) => !linkedDocs.includes(d) && tokens(d.text + ' ' + d.name).some((t) => terms.includes(t)));
  const relatedDocs = [...linkedDocs, ...matchedDocs].slice(0, 3);
  const showCitations = settingsFor(store, user.orgId).showCitations;
  const ratio = scored[0].matched.size / Math.max(1, terms.length);

  return {
    answer: showCitations ? parts.join('\n\n') : parts.join('\n\n').replace(/ \[\d+\]/g, ''),
    confidence: ratio >= 0.6 ? 'High confidence' : 'Partial evidence',
    sources: scored.map((r) => r.k.title).concat(relatedDocs.map((d) => d.name)),
    citationsHidden: !showCitations,
    citations: (showCitations ? scored : []).map((r, n) => ({ n: n + 1, id: r.k.id, title: r.k.title, owner: nameOf(store, r.k.ownerId), verifiedAt: fmtDate(r.k.verifiedAt) })),
    provider: 'bb-retrieval v1 (lexical, permission-aware)',
  };
}

// ---------------------------------------------------------------- dashboard

export function dashboard(user: User) {
  const store = db();
  const items = visibleKnowledge(user).filter((k) => !['Archived', 'Rejected'].includes(k.status));
  const risks = computeRisks(user);
  const verified = items.filter((k) => k.status === 'Verified').length;
  const avgRisk = risks.length ? risks.reduce((s, r) => s + r.score, 0) / risks.length : 0;
  const recentVerified = items.filter((k) => k.verifiedAt && Date.now() - new Date(k.verifiedAt).getTime() < 30 * DAY).length;
  return {
    areas: new Set(items.map((k) => k.area)).size,
    items: items.length,
    verified,
    criticalRisks: risks.filter((r) => r.level === 'Critical').length,
    activeTransfers: store.transfers.filter((t) => t.orgId === user.orgId && t.status !== 'Verified').length,
    healthScore: Math.round((verified / Math.max(1, items.length)) * 50 + (100 - avgRisk) * 0.5),
    healthDelta: recentVerified,
    reviewCount: items.filter((k) => k.status === 'Review').length,
    onboarding: onboarding(user),
  };
}

/** Older events without references: only these kinds never contain a title, file name or question. */
const OLD_EVENTS_WITHOUT_TITLES = ['Organization created', 'Teammate added', 'Role changed', 'Person removed', 'Settings updated', 'Transfer planned', 'Successor verified', 'Critical risk detected'];

/** The event as this person may read it, or null if they should not know about it. */
function eventText(store: StoreShape, user: User, a: AuditEvent) {
  if (REVIEWERS.includes(user.role)) return a.detail;
  if (a.template === undefined || !a.refs) return OLD_EVENTS_WITHOUT_TITLES.includes(a.action) ? a.detail : 'Details of this older event are visible to reviewers';
  const canSeeItem = (id: string) => {
    const k = store.knowledge.find((x) => x.id === id && x.orgId === user.orgId);
    return Boolean(k) && canSeeRestricted(user, k!);
  };
  const shown = (r: EventRef) => {
    if (r.kind === 'person') return r.id === user.id;
    if (r.kind === 'knowledge') return canSeeItem(r.id);
    if (r.kind === 'document') {
      const d = store.documents.find((x) => x.id === r.id && x.orgId === user.orgId);
      return Boolean(d) && canSeeDocument(store, user, d!);
    }
    const i = store.interviews.find((x) => x.id === r.id && x.orgId === user.orgId);
    return Boolean(i) && (!i!.knowledgeId || canSeeItem(i!.knowledgeId));
  };
  if (a.refs.some((r) => r.kind !== 'person' && !shown(r))) return null;
  return fillEvent(a.template, a.refs, shown);
}

export function activity(user: User) {
  const store = db();
  return store.audit
    .filter((a) => a.orgId === user.orgId)
    .map((a) => ({ id: a.id, title: a.action, detail: eventText(store, user, a), time: relative(a.at), tone: a.tone }))
    .filter((a) => a.detail !== null)
    .slice(0, 15); // after the filter, because a shorter list would show that something was left out
}

// ---------------------------------------------------------------- onboarding

/** Getting-started checklist, computed from real data in the user's organization. */
export function onboarding(user: User) {
  const store = db();
  const org = user.orgId;
  const people = store.users.filter((u) => u.orgId === org);
  const steps = [
    { key: 'reviewer', title: 'Add a reviewer', detail: 'Someone other than the expert must verify knowledge.', href: '/admin',
      done: people.some((u) => ['Reviewer', 'Manager'].includes(u.role) || (u.role === 'Admin' && u.id !== user.id)) },
    { key: 'successor', title: 'Add a successor', detail: 'The person who will take over the knowledge.', href: '/admin',
      done: people.some((u) => u.role === 'Successor') },
    { key: 'interview', title: 'Capture knowledge in an interview', detail: 'Text or voice. A handover document is generated at the end.', href: '/interview',
      done: store.interviews.some((i) => i.orgId === org && i.status === 'Completed' && !isHiddenItem(store, user, i.knowledgeId)) },
    { key: 'verify', title: 'Verify a knowledge item', detail: 'A reviewer approves it in the review queue.', href: '/review',
      done: visibleKnowledge(user).some((k) => k.status === 'Verified') },
    { key: 'evidence', title: 'Upload supporting evidence', detail: 'Link a document to a knowledge item.', href: '/documents',
      done: store.documents.some((d) => d.orgId === org && (d.linkedKnowledgeIds ?? []).length > 0 && canSeeDocument(store, user, d)) },
    { key: 'transfer', title: 'Plan a transfer', detail: 'Assign a successor and a task sequence.', href: '/transfers',
      done: store.transfers.some((t) => t.orgId === org) },
    { key: 'ask', title: 'Ask the assistant', detail: 'Get a cited answer from verified knowledge.', href: '/assistant',
      done: store.audit.some((a) => a.orgId === org && a.action === 'Assistant query') },
  ];
  const completed = steps.filter((s) => s.done).length;
  return { steps, completed, total: steps.length, done: completed === steps.length };
}
