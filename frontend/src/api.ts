/** Requests to our backend. The session is an HttpOnly cookie, so this code never sees it. */

export interface Me {
  email: string;
  role: "ADMIN" | "OFFICER";
  bank: string | null;
  bank_name: string | null;
  approved: boolean;
  suspended: boolean;
}

export interface Bank {
  bank: string;
  name: string;
  status: "NO_OFFICER" | "WAITING" | "APPROVED" | "SUSPENDED";
}

export interface Officer {
  user_key: number;
  email: string;
  bank: string;
  approved: boolean;
  signed_up_at: string;
}

export interface BankActivity {
  bank: string;
  name: string;
  open_cases: number;
  closed_cases: number;
  urgent_cases: number;
  active_freezes: number;
  active_frozen_amount: number;
  corrections: number;
}

export interface ActivityStep {
  step_key: number;
  run_id: string;
  case_id: string | null;
  bank: string | null;
  at: string;
  kind: string;
  summary: string;
  result: string | null;
  unsure: string | null;
}

export interface AdminActivity {
  banks: BankActivity[];
  recent_steps: ActivityStep[];
}

export interface FailedEvent {
  run_id: string;
  n: number;
  kind: string;
  at: string;
  attempts: number;
  handled: boolean;
  error: string;
}

export interface FailedLlmCall {
  call_key: number;
  run_id: string | null;
  case_id: string | null;
  bank: string | null;
  task: string;
  model: string;
  error: string;
  cost_usd: number;
  took_ms: number;
  called_at: string;
}

export interface AdminFailures {
  events: FailedEvent[];
  llm_errors: FailedLlmCall[];
}

export interface ModelCost {
  model: string;
  calls: number;
  failed_calls: number;
  input_tokens: number;
  cached_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export interface CaseCost {
  case_key: number;
  run_id: string;
  case_id: string;
  bank: string;
  kind: string;
  outcome: string | null;
  calls: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
}

export interface AdminCosts {
  total_cost_usd: number;
  total_calls: number;
  total_input_tokens: number;
  total_cached_tokens: number;
  total_output_tokens: number;
  unassigned_cost_usd: number;
  unassigned_calls: number;
  by_model: ModelCost[];
  by_case: CaseCost[];
}

export interface Notice {
  notice_key: number;
  title: string;
  body: string;
  written_at: string;
}

export interface BankDocument {
  document_id: string;
  issuer: string;
  title: string;
  issued: string;
  effective: string;
  replaces: string | null;
  body: string;
  run_id: string | null;
}

export interface CaseSummary {
  case_key: number;
  run_id: string;
  case_id: string;
  bank: string;
  role: "HOME" | "FREEZE_BANK";
  kind: string;
  urgent: boolean;
  unsure: string | null;
  stolen_amount: number | null;
  outcome: string | null;
  opened_at: string;
  closed_at: string | null;
  freeze_count: number;
  active_freeze_amount: number;
}

export interface Freeze {
  freeze_id: string;
  case_key: number;
  case_id: string;
  run_id: string;
  case_bank: string;
  bank: string;
  account_id: string;
  amount: number;
  kind: string;
  status: string;
  basis: string;
  since: string;
  renewed_at: string;
}

export interface StepCorrection {
  correction_key: number;
  step_key: number;
  written_by: string;
  why: string;
  written_at: string;
}

export interface CorrectionSummary {
  correction_key: number;
  case_key: number;
  case_id: string;
  run_id: string;
  step_key: number;
  step_kind: string;
  step_summary: string;
  written_by: string;
  why: string;
  written_at: string;
}

export interface Step {
  step_key: number;
  at: string;
  kind: string;
  summary: string;
  result: string | null;
  reason: string | null;
  documents: string[];
  evidence: string[];
  unsure: string | null;
  corrections: StepCorrection[];
}

export interface Movement {
  ref: string;
  at: string;
  amount: number;
  from_account: string;
  to_account: string;
  to_bank: string;
  verdict: "CRIMINAL" | "UNSURE" | "HONEST" | null;
}

export interface LinkedCase {
  case_key: number;
  case_id: string;
  run_id: string;
  bank: string;
  stolen_amount: number | null;
  outcome: string | null;
  opened_at: string;
  shared_accounts: string[];
  can_open: boolean;
}

export interface LinkedCluster {
  run_id: string;
  account_id: string;
  bank: string;
  cases: LinkedCase[];
}

export interface CaseDetail {
  case_key: number;
  run_id: string;
  case_id: string;
  bank: string;
  role: "HOME" | "FREEZE_BANK";
  kind: string;
  urgent: boolean;
  unsure: string | null;
  stolen_amount: number | null;
  outcome: string | null;
  opened_at: string;
  closed_at: string | null;
  customer_id: string | null;
  message_to_caller: string | null;
  report_to_bank: string | null;
  freezes: Freeze[];
  steps: Step[];
  movements: Movement[];
  linked_cases: LinkedCase[];
}

/** The message is always a sentence that we can show. `status` is 0 when there was no answer at all. */
export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function get<T>(path: string): Promise<T> {
  return send("GET", path);
}

export function post<T = void>(path: string, body?: object): Promise<T> {
  return send("POST", path, body);
}

export function put<T = void>(path: string, body?: object): Promise<T> {
  return send("PUT", path, body);
}

export function del(path: string): Promise<void> {
  return send("DELETE", path);
}

async function send<T>(method: string, path: string, body?: object): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body && { "Content-Type": "application/json" },
      body: body && JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
  const text = await response.text();
  if (!response.ok) throw new ApiError(response.status, readProblem(text));
  return (text ? JSON.parse(text) : undefined) as T;
}

/** The backend explains a refusal in `detail`: one sentence, or a list when a field is wrong. */
function readProblem(text: string): string {
  try {
    const { detail } = JSON.parse(text);
    return typeof detail === "string" ? detail : detail[0].msg;
  } catch {
    return "The server had a problem. Try again in a moment.";
  }
}
