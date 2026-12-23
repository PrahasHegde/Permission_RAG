export type Classification = "public" | "internal" | "confidential" | "restricted";

export interface User {
  user_id: string;
  tenant_id: string;
  roles: string[];
  clearance: Classification;
  api_key?: string; // demo personas only
}

export interface Profile extends User {
  display_name: string;
  active: boolean;
  has_password: boolean;
  must_change_password: boolean;
  sso: boolean;
  created_at: string;
}

export interface Source {
  doc_id: string;
  title: string;
  chunk_id: string;
  classification: Classification;
  distance: number;
  cited: boolean;
  text: string;
}

export interface RetrievalFilter {
  tenant_id: string;
  max_class_level: number;
  roles_any: string[];
  user_id: string;
}

export interface QueryResponse {
  request_id: string;
  answer: string;
  sources: Source[];
  model: string | null;
  provider: string | null;
  filter: RetrievalFilter | null; // null in a conversation shared by someone else
  blocked: number;
  latency_ms: number;
  retrieval: { mode: "hybrid" | "vector"; queries: string[]; candidates: number; below_cutoff: number; min_similarity: number } | null;
  unknown_citations: string[];
  masked?: Record<string, number>; // absent on answers saved by older versions
}

export interface Workspace {
  name: string;
  accent: "indigo" | "blue" | "teal" | "emerald" | "rose" | "orange";
  welcome: string;
  notice: string;
  suggestions: string[];
  masking: "off" | "hosted" | "always";
  retention_days: number;
}

export interface Exposure {
  doc_id: string;
  title: string;
  classification: Classification;
  findings: Record<string, number>;
  readers: number;
  people: number;
  owner: string | null;
  severity: "high" | "medium";
  reasons: string[];
}

export interface SharedConversation {
  id: string;
  user_id: string;
  title: string;
  updated_at: string;
  messages: (Omit<SavedMessage, "question"> & { question: string | null })[];
}

export interface Conversation {
  id: string;
  title: string;
  shared: number;
  created_at: string;
  updated_at: string;
}

export interface SavedMessage {
  id: string;
  question: string;
  status: "ok" | "error" | "cancelled";
  error: string | null;
  feedback: 1 | -1 | null;
  created_at: string;
  withheld: boolean;
  response: QueryResponse | null;
}

export interface LibraryDoc {
  doc_id: string;
  tenant_id: string;
  title: string;
  classification: Classification;
  version: number;
  chunks: number;
  source: string;
  updated_at: string;
  owner: string | null;
  review_by: string | null;
  findings?: Record<string, number>;
  can_read: boolean;
  can_manage: boolean;
  allowed_roles?: string[];
  allowed_users?: string[];
  updated_by?: string;
  text?: string | null;
}

export interface DocVersion {
  version: number;
  title: string;
  classification: Classification;
  note: string;
  created_by: string;
  created_at: string;
  can_read: boolean;
}

export interface AccessRequest {
  id: string;
  user_id: string;
  topic: string;
  reason: string;
  status: "pending" | "approved" | "denied";
  note: string | null;
  doc_id?: string | null;
  resolved_by?: string | null;
  created_at: string;
  resolved_at: string | null;
}

export type Outcome = "answered" | "unanswered" | "failed";

export interface Analytics {
  days: number;
  totals: { queries: number; users: number; blocked_by_postcheck: number } & Record<Outcome, number>;
  latency_ms: { p50: number | null; p95: number | null };
  feedback: { up: number; down: number };
  daily: ({ date: string } & Record<Outcome, number>)[];
  top_documents: { doc_id: string; queries: number }[];
  top_users: { user_id: string; queries: number }[];
  unanswered: { seq: number; ts: string; user_id: string; question: string }[];
}

export interface ComponentHealth {
  provider?: string;
  model?: string;
  hosted?: boolean;
  ok: boolean;
  detail?: string | null;
}

export interface Health {
  llm: ComponentHealth;
  embeddings: ComponentHealth;
  demo_mode: boolean;
  public_demo: boolean;
  top_k: number;
  max_upload_mb: number;
}

export interface MatrixDoc {
  doc_id: string;
  title: string;
  tenant_id: string;
  chunks: number;
  classification: Classification;
  allowed_roles: string[];
  allowed_users: string[];
  access: Record<string, boolean>;
  reasons: Record<string, string>;
}

export interface Matrix {
  users: User[];
  documents: MatrixDoc[];
}

export interface AuditEntry {
  seq: number;
  hash: string;
  ts: string;
  event: string;
  tenant_id: string;
  user_id: string;
  request_id: string;
  roles?: string[];
  clearance?: Classification;
  question?: string;
  filter?: RetrievalFilter | null;
  retrieved?: { chunk_id: string; doc_id: string; classification: Classification; distance: number }[];
  blocked_by_postcheck?: string[];
  model?: string | null;
  llm_provider?: string | null;
  answer_sha256?: string | null;
  latency_ms?: number;
  status?: string;
  error?: string | null;
  doc_id?: string;
  classification?: Classification;
  allowed_roles?: string[];
  allowed_users?: string[];
  chunks?: number;
  [extra: string]: unknown;
}

export interface VerifyResult {
  ok: boolean;
  entries_checked: number;
  head_hash?: string;
  bad_seq?: number;
  problem?: string;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export const CLASS_LEVELS: Classification[] = ["public", "internal", "confidential", "restricted"];
export const uid = (u: Pick<User, "tenant_id" | "user_id">) => `${u.tenant_id}/${u.user_id}`;

/** Fired when the session has ended, so the app can go back to the sign-in page. */
export const SIGNED_OUT = "prag-signed-out";

interface Options {
  method?: string;
  body?: unknown; // JSON, or FormData for uploads
  apiKey?: string | null; // act as someone else than the signed-in user (demo comparison)
  signal?: AbortSignal;
}

async function send(path: string, { method, body, apiKey, signal }: Options): Promise<Response> {
  const form = body instanceof FormData;
  const res = await fetch(path, {
    method: method ?? "GET",
    headers: { ...(form || body === undefined ? {} : { "Content-Type": "application/json" }), ...(apiKey ? { "X-API-Key": apiKey } : {}) },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    signal,
  });
  if (res.ok) return res;
  if (res.status === 401 && !apiKey && !path.startsWith("/auth/login") && path !== "/me") window.dispatchEvent(new Event(SIGNED_OUT));
  const d = ((await res.json().catch(() => null)) as { detail?: unknown } | null)?.detail;
  const msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((x: { msg: string }) => x.msg).join("; ") : res.statusText;
  throw new ApiError(res.status, msg || `HTTP ${res.status}`);
}

export async function api<T>(path: string, opts: Options = {}): Promise<T> {
  const res = await send(path, opts);
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export interface ChatHandlers {
  start: (r: QueryResponse & { conversation_id: string; message_id: string }) => void;
  token: (t: string) => void;
  done: (r: QueryResponse) => void;
}

/** POST /chat and dispatch its server-sent events. Rejects if the server reports an error or the stream is cut off. */
export async function streamChat(question: string, conversationId: string | null, on: ChatHandlers, signal: AbortSignal): Promise<void> {
  const res = await send("/chat", { method: "POST", body: { question, conversation_id: conversationId }, signal });
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "";
  let finished = false;
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    const blocks = buf.split("\n\n");
    buf = blocks.pop()!;
    for (const block of blocks) {
      const m = /^event: (\w+)\ndata: (.*)$/s.exec(block);
      if (!m) continue;
      const data = JSON.parse(m[2]);
      if (m[1] === "error") throw new Error(data);
      if (m[1] === "done") finished = true;
      on[m[1] as keyof ChatHandlers]?.(data);
    }
  }
  if (!finished) throw new Error("The connection was cut off before the answer finished.");
}

export const isAdmin = (u: User) => u.roles.includes("admin");
export const isAuditor = (u: User) => u.roles.includes("auditor");
export const level = (c: Classification) => CLASS_LEVELS.indexOf(c);

/** Client-side preview of the policy; the server's can_access() decides. */
export const wouldRead = (u: Pick<User, "user_id" | "roles" | "clearance">, d: { classification: Classification; allowed_roles: string[]; allowed_users: string[] }) =>
  level(u.clearance) >= level(d.classification) &&
  (d.allowed_roles.includes("*") || u.roles.some((r) => d.allowed_roles.includes(r)) || d.allowed_users.includes(u.user_id));

export const fmtDate = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

/** Review dates are plain days, so compare them with today's date in the user's own time zone. */
export const isOverdue = (d: Pick<LibraryDoc, "review_by"> | undefined) => !!d?.review_by && d.review_by < new Date().toLocaleDateString("sv");
export const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
