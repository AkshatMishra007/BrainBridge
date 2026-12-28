'use client';

import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

export interface KnowledgeItem {
  id: string; title: string; type: string; area: string; owner: string; ownerId: string; authorId?: string | null;
  status: 'Draft' | 'Review' | 'Verified' | 'Outdated' | 'Archived' | 'Rejected';
  confidentiality: 'Internal' | 'Restricted';
  updatedAt: string; reviewDate: string | null; reviewOverdue?: boolean; coverage: number; description: string;
  steps: string[]; exceptions: string[]; contacts: string[]; gaps: string[];
  source?: string | null; sourceInterviewId?: string | null; verifiedAt?: string | null; verifiedBy?: string | null;
  reviewNote?: string | null; versions: { version: number; editedBy: string; at: string | null }[];
  documents: { id: string; name: string; type: string; status: string }[];
}
export interface KnowledgeVersion {
  version: number; title: string | null; description: string; steps: string[]; exceptions: string[]; contacts: string[]; editedBy: string; at: string | null;
}
export interface Risk {
  id: string; title: string; owner: string; ownerId: string; level: string; score: number; area: string; summary: string;
  factors: { expertise: number; documentation: number; freshness: number; backup: number };
  reasons: string[]; itemCount: number; experts: string[];
}
export interface TransferTask { id: string; title: string; status: 'Pending' | 'In Progress' | 'Completed'; evidence?: string; hiddenFromSuccessor?: boolean }
export interface Transfer {
  id: string; title: string; area: string; owner: string; ownerId: string; successor: string; successorId: string;
  status: string; progress: number; due: string | null; taskCount: number; completedTasks: number;
  tasks: TransferTask[]; readinessNote: string | null; verifiedBy: string | null;
}
export interface Document {
  id: string; name: string; type: string; status: string; size: string; updatedAt: string; linkedItems: number; area: string; preview: string;
  uploadedBy: string; uploadedById: string; words: number;
  linked: { id: string; title: string; status: string; ownerId: string | null }[];
  hasFile?: boolean; problem?: string | null;
}
export interface DocumentDetail extends Document { text: string; truncated: boolean }
export interface Activity { id: string; title: string; detail: string; time: string; tone: string; href?: string | null }
export interface Todo { kind: 'interview' | 'knowledge' | 'transfer' | 'review'; title: string; detail: string; href: string }
export interface DashboardSummary {
  areas: number; items: number; verified: number; criticalRisks: number; activeTransfers: number;
  healthScore: number; healthDelta: number; reviewCount: number;
  onboarding: {
    steps: { key: string; title: string; detail: string; href: string; done: boolean }[];
    completed: number; total: number; done: boolean;
  };
}
export interface Interview {
  id: string; area: string; topic: string; mode: string; status: 'In Progress' | 'Completed'; progress: number;
  coverage: { slot: string; label: string; covered: boolean }[];
  messages: { role: 'assistant' | 'user'; slot?: string; text: string; at: string }[];
  currentQuestion: { slot?: string; text: string } | null; knowledgeId: string | null; provider: string; updatedAt: string;
  userId?: string; expert?: string; requestedBy?: string | null; requestedById?: string | null;
}
export interface SessionUser { id: string; name: string; email: string; role: string; team: string }
export interface OrgSettings {
  reviewIntervalDays: 30 | 60 | 90 | 180;
  showCitations: boolean;
  allowResume: boolean;
  defaultInterviewMode: 'text' | 'voice';
  requireReviewNote: boolean;
  aiProcessing: boolean;
  aiAnswers: boolean;
}
export interface Session {
  user: SessionUser; org: { id: string; name: string; plan: string }; settings: OrgSettings;
}
export interface OrgInfo {
  aiConfigured?: boolean;
  org: { id: string; name: string; plan: string }; settings: OrgSettings;
  stats?: { people: number; items: number; documents: number; interviews: number };
}
export interface OrgUser extends SessionUser { orgId: string; ownedItems: number; active?: boolean }
export interface Invitation { id: string; email: string; role: string; team: string; invitedBy: string; expires: string | null; expired: boolean }
export interface AskResult {
  id?: string; generated?: boolean;
  answer: string; confidence: string; sources: string[]; provider: string; citationsHidden?: boolean;
  citations: { n: number; kind?: 'knowledge' | 'document'; id: string; title: string; owner: string; verifiedAt: string | null }[];
}

export interface SavedAnswer extends AskResult { id: string; question: string; feedback: 'helpful' | 'not_helpful' | null; time: string; sourcesChanged: boolean }
export interface UnhelpfulAnswer { id: string; question: string; note: string | null; askedBy: string; time: string; confidence: string; sources: string[] }
export interface AuthOptions { demo: boolean; email: boolean; maxUploadBytes: number }
export interface KnowledgeInput {
  title: string; type: string; area: string; description: string; steps: string[]; exceptions: string[]; contacts: string[];
  gaps?: string[]; confidentiality?: string; ownerId?: string;
}

/** The answer to a sign-up. It is the same whether or not the address already has an account. */
export interface PendingSignup { registration: string; message: string }

async function api<T>(url: string, init?: { method?: string; body?: unknown }): Promise<T> {
  return (await request<T>(url, init)).data;
}

async function request<T>(url: string, init?: { method?: string; body?: unknown }): Promise<{ data: T; headers: Headers }> {
  const res = await fetch(url, {
    method: init?.method ?? 'GET',
    headers: init?.body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: init?.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && typeof window !== 'undefined' && !url.startsWith('/api/auth/')) {
    // Stale or invalid session: clear the cookie, then go to sign-in.
    await fetch('/api/auth/logout', { method: 'POST' }).catch(() => undefined);
    window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
  }
  if (!res.ok) throw new Error((data as { error?: string }).error || `Request failed (${res.status})`);
  return { data: data as T, headers: res.headers };
}

const FRESH = 15_000;
const get = <T>(key: unknown[], url: string) => ({ queryKey: key, queryFn: () => api<T>(url), staleTime: FRESH });

function useGet<T>(key: unknown[], url: string, enabled = true) {
  return useQuery({ ...get<T>(key, url), enabled });
}

export const getGetKnowledgeQueryKey = (id: string) => ['knowledge', id];
export const getListKnowledgeQueryKey = (params?: { query?: string; status?: string }) => ['knowledge', params];

function useInvalidateAll() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries();
}

export const useHealthCheck = () => useGet<{ status: string; providers?: Record<string, string> }>(['health'], '/api/healthz');
export const useSession = () => useGet<Session>(['session'], '/api/session');
export const useGetDashboardSummary = () => useGet<DashboardSummary>(['dashboard-summary'], '/api/dashboard/summary');
export function useListKnowledge(params?: { query?: string; status?: string }) {
  const sp = new URLSearchParams();
  if (params?.query) sp.set('query', params.query);
  if (params?.status && params.status !== 'All') sp.set('status', params.status);
  const qs = sp.toString();
  return useGet<KnowledgeItem[]>(getListKnowledgeQueryKey(params), `/api/knowledge${qs ? `?${qs}` : ''}`);
}

/** One page of the library, with the number of all matches. */
type KnowledgeParams = { query?: string; status?: string; type?: string; area?: string; owner?: string; overdue?: boolean; limit: number; offset: number };
export const KNOWLEDGE_PAGE_SIZE = 25;
function knowledgePage(params: KnowledgeParams) {
  const sp = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value !== undefined && value !== false && value !== 'All') sp.set(key, String(value));
  return {
    // Only what is really asked for, so that the page and usePrefetchTab share one entry.
    queryKey: ['knowledge-page', sp.toString()],
    queryFn: async () => {
      const { data, headers } = await request<KnowledgeItem[]>(`/api/knowledge?${sp}`);
      return { items: data, total: Number(headers.get('x-total-count') ?? data.length) };
    },
    staleTime: FRESH,
  };
}
export const useKnowledgePage = (params: KnowledgeParams) => useQuery({ ...knowledgePage(params), placeholderData: keepPreviousData });
export const useKnowledgeVersion = (id: string, version: number | null) =>
  useGet<KnowledgeVersion>(['knowledge-version', id, version], `/api/knowledge/${id}/versions/${version}`, version !== null);
export const useGetKnowledge = (id: string) => useGet<KnowledgeItem>(getGetKnowledgeQueryKey(id), `/api/knowledge/${id}`, Boolean(id));
export const useListRisks = () => useGet<Risk[]>(['risks'], '/api/risks');
export const useListTransfers = () => useGet<Transfer[]>(['transfers'], '/api/transfers');
export const useListDocuments = () =>
  useQuery({
    queryKey: ['documents'],
    queryFn: () => api<Document[]>('/api/documents'),
    staleTime: 15_000,
    // Each request also indexes a few waiting files, so keep going while some are left.
    refetchInterval: (query) => (query.state.data?.some((d) => d.status === 'Processing') ? 15_000 : false),
  });
export const useListActivity = (limit = 15) => useGet<Activity[]>(['activity', limit], `/api/activity?limit=${limit}`);
export const useMyTasks = () => useGet<Todo[]>(['tasks'], '/api/tasks');
export const useListAreas = () => useGet<string[]>(['areas'], '/api/areas');
export const useAuthOptions = () => useGet<AuthOptions>(['auth-options'], '/api/auth/options');
export const useInvitations = (enabled: boolean) => useGet<Invitation[]>(['invitations'], '/api/invitations', enabled);
export const useAssistantHistory = () => useGet<SavedAnswer[]>(['assistant-history'], '/api/assistant/history');
export const useUnhelpfulAnswers = (enabled: boolean) => useGet<UnhelpfulAnswer[]>(['assistant-feedback'], '/api/assistant/feedback', enabled);
/** What each tab shows first. Has to use the same keys as the hooks above, which tests/browser/test_navigation.py checks. */
const TAB_DATA: Record<string, () => { queryKey: unknown[]; queryFn: () => Promise<unknown>; staleTime: number }[]> = {
  '/': () => [get(['dashboard-summary'], '/api/dashboard/summary'), get(['risks'], '/api/risks'), get(['transfers'], '/api/transfers')],
  '/knowledge': () => [knowledgePage({ limit: KNOWLEDGE_PAGE_SIZE, offset: 0 }), get(['areas'], '/api/areas')],
  '/review': () => [get(getListKnowledgeQueryKey({ status: 'Review' }), '/api/knowledge?status=Review')],
  '/interview': () => [get(['interviews'], '/api/interviews')],
  '/risk': () => [get(['risks'], '/api/risks')],
  '/transfers': () => [get(['transfers'], '/api/transfers'), get(['users'], '/api/users')],
  '/assistant': () => [get(['assistant-history'], '/api/assistant/history')],
  '/documents': () => [get(['documents'], '/api/documents')],
};

/**
 * Loads a tab's data while the pointer rests on its link, so that it is often there before the click. Goes into the same
 * cache as the page's own requests: in this browser only, emptied by signing out, and asked again after FRESH.
 */
export function usePrefetchTab() {
  const qc = useQueryClient();
  return (href: string) => TAB_DATA[href]?.().forEach((query) => void qc.prefetchQuery(query));
}

export const useListInterviews = () => useGet<Interview[]>(['interviews'], '/api/interviews');
export const useListUsers = () => useGet<OrgUser[]>(['users'], '/api/users');
export const useOrg = () => useGet<OrgInfo>(['org'], '/api/org');
export const useDocument = (id: string | null) => useGet<DocumentDetail>(['document', id], `/api/documents/${id}`, Boolean(id));

export function useUpdateOrg() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (data: { name?: string; settings?: Partial<OrgSettings> }) => api<OrgInfo>('/api/org', { method: 'PATCH', body: data }),
    onSuccess: invalidate,
  });
}

export function useUpdateDocument() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ id, ...data }: { id: string; link?: string; unlink?: string; area?: string }) =>
      api<Document>(`/api/documents/${id}`, { method: 'PATCH', body: data }),
    onSuccess: invalidate,
  });
}

export function useDeleteDocument() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (id: string) => api(`/api/documents/${id}`, { method: 'DELETE' }),
    onSuccess: invalidate,
  });
}

export function useRemoveUser() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (id: string) => api(`/api/users/${id}`, { method: 'DELETE' }),
    onSuccess: invalidate,
  });
}

export function useLogin() {
  return useMutation({
    mutationFn: (data: { email: string; password: string }) => api<Session>('/api/auth/login', { method: 'POST', body: data }),
  });
}

export function useSignup() {
  return useMutation({
    mutationFn: (data: { name: string; email: string; password: string; organization: string }) =>
      api<PendingSignup>('/api/auth/signup', { method: 'POST', body: data }),
  });
}

/** Sends the confirmation email again: after signing up (registration) or from an expired link (token). */
export function useResendConfirmation() {
  return useMutation({
    mutationFn: (data: { registration?: string; token?: string }) => api<PendingSignup>('/api/auth/resend', { method: 'POST', body: data }),
  });
}

export function useVerifyEmail() {
  return useMutation({
    mutationFn: (data: { token: string; password: string }) => api<Session>('/api/auth/verify', { method: 'POST', body: data }),
  });
}

export function useLogout() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api('/api/auth/logout', { method: 'POST' }),
    onSuccess: () => qc.clear(),
  });
}

export function useAddUser() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (data: { name: string; email: string; password: string; role: string; team?: string }) =>
      api<OrgUser>('/api/users', { method: 'POST', body: data }),
    onSuccess: invalidate,
  });
}

export function useReviewKnowledge() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; decision: string; note?: string; baseVersion?: number } & Partial<KnowledgeInput>) =>
      api<KnowledgeItem>(`/api/knowledge/${id}`, { method: 'PATCH', body }),
    onSuccess: invalidate,
  });
}

export function useCreateTransfer() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ data }: { data: { title: string; successorId?: string; successor?: string; ownerId?: string; area?: string; dueDays?: number } }) =>
      api<Transfer>('/api/transfers', { method: 'POST', body: data }),
    onSuccess: invalidate,
  });
}

export function useUpdateTransferTask() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ transferId, taskId, status, evidence }: { transferId: string; taskId: string; status: string; evidence?: string }) =>
      api<Transfer>(`/api/transfers/${transferId}/tasks/${taskId}`, { method: 'PATCH', body: { status, evidence } }),
    onSuccess: invalidate,
  });
}

export function useVerifyTransfer() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ id, note }: { id: string; note: string }) => api<Transfer>(`/api/transfers/${id}/verify`, { method: 'POST', body: { note } }),
    onSuccess: invalidate,
  });
}

export function useAskAssistant() {
  return useMutation({
    mutationFn: ({ data }: { data: { question: string } }) => api<AskResult>('/api/assistant/ask', { method: 'POST', body: data }),
  });
}

export function useCreateInterview() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ data }: { data: { area: string; topic?: string; mode: string; userId?: string } }) =>
      api<Interview>('/api/interviews', { method: 'POST', body: data }),
    onSuccess: invalidate,
  });
}

export function useAnswerInterview() {
  return useMutation({
    mutationFn: ({ id, answer }: { id: string; answer: string }) =>
      api<Interview>(`/api/interviews/${id}/answer`, { method: 'POST', body: { answer } }),
  });
}

export function useCompleteInterview() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (id: string) => api<{ interview: Interview; knowledge: KnowledgeItem }>(`/api/interviews/${id}/complete`, { method: 'POST' }),
    onSuccess: invalidate,
  });
}

export function useUploadDocument() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: (data: { name: string; text?: string; base64?: string; sizeBytes: number; area?: string; knowledgeId?: string }) =>
      api<Document>('/api/documents', { method: 'POST', body: data }),
    onSuccess: invalidate,
  });
}

export function useUpdateUser() {
  const invalidate = useInvalidateAll();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; role?: string; name?: string; team?: string; active?: boolean }) =>
      api<OrgUser>(`/api/users/${id}`, { method: 'PATCH', body }),
    onSuccess: invalidate,
  });
}

export function useResetDemo() {
  const invalidate = useInvalidateAll();
  return useMutation({ mutationFn: () => api('/api/admin/reset', { method: 'POST' }), onSuccess: invalidate });
}

/** A change through the API after which everything on the page is loaded again. */
function useChange<Input, Output = { ok: boolean }>(call: (input: Input) => Promise<Output>) {
  const invalidate = useInvalidateAll();
  return useMutation({ mutationFn: call, onSuccess: invalidate });
}

export const useCreateKnowledge = () =>
  useChange((body: KnowledgeInput & { submit?: boolean }) => api<KnowledgeItem>('/api/knowledge', { method: 'POST', body }));
export const useRetryDocument = () => useChange((id: string) => api<Document>(`/api/documents/${id}/retry`, { method: 'POST' }));
export const useDiscardInterview = () => useChange((id: string) => api<{ ok: boolean }>(`/api/interviews/${id}`, { method: 'DELETE' }));

export const useUpdateTransfer = () =>
  useChange(({ id, ...body }: { id: string; title?: string; ownerId?: string; successorId?: string; dueDays?: number }) =>
    api<Transfer>(`/api/transfers/${id}`, { method: 'PATCH', body }));
export const useCancelTransfer = () => useChange((id: string) => api<{ ok: boolean }>(`/api/transfers/${id}`, { method: 'DELETE' }));
export const useAddTransferTask = () =>
  useChange(({ id, title }: { id: string; title: string }) => api<Transfer>(`/api/transfers/${id}/tasks`, { method: 'POST', body: { title } }));
export const useRemoveTransferTask = () =>
  useChange(({ id, taskId }: { id: string; taskId: string }) => api<Transfer>(`/api/transfers/${id}/tasks/${taskId}`, { method: 'DELETE' }));

export const useInvite = () =>
  useChange((body: { email: string; role: string; team?: string }) => api<Invitation>('/api/invitations', { method: 'POST', body }));
export const useResendInvitation = () => useChange((id: string) => api<Invitation>(`/api/invitations/${id}/resend`, { method: 'POST' }));
export const useWithdrawInvitation = () => useChange((id: string) => api<{ ok: boolean }>(`/api/invitations/${id}`, { method: 'DELETE' }));

export const useClearHistory = () => useChange((_: void) => api<{ ok: boolean }>('/api/assistant/history', { method: 'DELETE' }));
export const useAnswerFeedback = () =>
  useChange(({ id, ...body }: { id: string; value: 'helpful' | 'not_helpful' | null; note?: string }) =>
    api<{ ok: boolean }>(`/api/assistant/messages/${id}/feedback`, { method: 'POST', body }));

export const useChangePassword = () =>
  useChange((body: { current: string; password: string }) => api<Session>('/api/auth/password', { method: 'POST', body }));
export const useForgotPassword = () =>
  useMutation({ mutationFn: (body: { email: string }) => api<{ message: string }>('/api/auth/forgot', { method: 'POST', body }) });
export const useResetPassword = () =>
  useMutation({ mutationFn: (body: { token: string; password: string }) => api<Session>('/api/auth/reset', { method: 'POST', body }) });
export const useReadInvitation = () =>
  useMutation({
    mutationFn: (token: string) =>
      api<{ organization: string; invitedBy: string | null; email: string; role: string; team: string }>('/api/auth/invitation', { method: 'POST', body: { token } }),
  });
export const useJoin = () =>
  useMutation({ mutationFn: (body: { token: string; name: string; password: string }) => api<Session>('/api/auth/join', { method: 'POST', body }) });

export interface Handover {
  id: string; title: string; area: string; type: string;
  expert: { name: string; team: string; role: string };
  generatedAt: string; status: string; verifiedBy: string | null; verifiedAt: string | null;
  coverage: number; provider: string; mode: string; knowledgeId: string | null;
  summary: string; steps: string[]; exceptions: string[]; contacts: string[]; tools: string[];
  readiness: string[]; gaps: string[];
  transfer: { title: string; successor: string; status: string; progress: number; due: string | null } | null;
  risk: { level: string; score: number; reasons: string[] } | null;
  transcript: { question: string; answer: string }[];
}
export const useHandover = (id: string) => useGet<Handover>(['handover', id], `/api/handover/${id}`, Boolean(id));
