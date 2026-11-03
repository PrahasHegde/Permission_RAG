export type Classification = "public" | "internal" | "confidential" | "restricted";

export interface User {
  user_id: string;
  tenant_id: string;
  roles: string[];
  clearance: Classification;
  api_key?: string;
}

export interface Source {
  doc_id: string;
  title: string;
  chunk_id: string;
  classification: Classification;
  distance: number;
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
  filter: RetrievalFilter;
  blocked: number;
  latency_ms: number;
  user: User;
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
  top_k: number;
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

export async function api<T>(path: string, opts: { method?: string; body?: unknown; apiKey?: string | null } = {}): Promise<T> {
  const res = await fetch(path, {
    method: opts.method ?? "GET",
    headers: { "Content-Type": "application/json", ...(opts.apiKey ? { "X-API-Key": opts.apiKey } : {}) },
    body: opts.body === undefined ? undefined : JSON.stringify(opts.body),
  });
  let data: unknown = null;
  try {
    data = await res.json();
  } catch {
    /* non-JSON body */
  }
  if (!res.ok) {
    const d = (data as { detail?: unknown } | null)?.detail;
    const msg = typeof d === "string" ? d : Array.isArray(d) ? d.map((x: { msg: string }) => x.msg).join("; ") : res.statusText;
    throw new ApiError(res.status, msg || `HTTP ${res.status}`);
  }
  return data as T;
}
