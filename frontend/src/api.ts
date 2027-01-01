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
  run_key: number | null;
  run_id: string | null;
}

/** Whole Taka. `loose` is neither frozen nor known to be cashed out. */
export interface Money {
  stolen: number;
  frozen: number;
  for_now: number;
  cash: number;
  loose: number;
}

export interface CaseSummary {
  case_key: number;
  run_key: number;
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
  customer_name: string | null;
  money: Money | null;
}

export interface Freeze {
  freeze_id: string;
  case_key: number;
  case_id: string;
  run_key: number;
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

export type ShouldBe = "HONEST" | "CRIMINAL";

export interface StepCorrection {
  correction_key: number;
  written_by: string;
  why: string;
  should_be: ShouldBe | null;
  written_at: string;
}

export interface UsedCase {
  case_key: number;
  case_id: string;
  run_id: string;
}

export interface CorrectionSummary extends Omit<StepCorrection, "should_be"> {
  /** Later cases where it counted */
  used_in: number[];
  used_in_cases?: UsedCase[];
  case_key: number;
  case_id: string;
  run_id: string;
  step_summary: string;
}

/** `can_open` is false for a case that doesn't involve this bank. */
export interface LinkedCase {
  case_key: number;
  case_id: string;
  bank: string;
  stolen_amount: number | null;
  shared_accounts: string[];
  can_open: boolean;
}

export interface LinkedCluster {
  run_key: number;
  run_id: string;
  account_id: string;
  bank: string;
  cases: LinkedCase[];
}

export interface CaseFile {
  id: string;
  name: string;
  content_type: string;
}

/** What stands behind a decision: a bank's transfer, or what a caller answered. */
export interface Evidence {
  title: string;
  at: string | null;
  text: string | null;
  facts: [string, string][];
  files: CaseFile[];
}

export interface AiCall {
  call_key: number;
  at: string;
  task: string;
  model: string;
  took_ms: number;
  cost_usd: number;
  error: string | null;
}

export interface Step {
  step_key: number;
  at: string;
  recorded_at: string;
  kind: string;
  summary: string;
  result: string | null;
  reason: string | null;
  documents: string[];
  evidence: string[];
  unsure: string | null;
  corrections: StepCorrection[];
  /** A correction of this step counts in later, similar cases. */
  can_teach: boolean;
  learned_from: { case_key: number; case_id: string; run_id: string; why: string } | null;
}

/** An account that stolen money reached. Only its own bank gets the account's id. */
export interface Stop {
  bank: string;
  account_id: string | null;
  verdict: "CRIMINAL" | "UNSURE" | "HONEST" | null;
  received: number;
  frozen: number;
  for_now: number;
}

/** `source` and `target` are positions in `stops`. */
export interface Trail {
  stops: Stop[];
  flows: { source: number; target: number; amount: number; at: string }[];
}

export interface CaseDetail {
  case_key: number;
  run_key: number;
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
  ai_calls: AiCall[];
  files: CaseFile[];
  customer_name: string | null;
  customer_wrote: string | null;
  money: Money | null;
  trail: Trail;
  linked_cases: LinkedCase[];
  llm_cost_usd: number;
  llm_calls: number;
}

export interface BankMoney extends Money {
  run_key: number;
  run_id: string;
  bank: string;
  name: string;
  cases: number;
  open_cases: number;
}

/** A request of ours that a bank refused. */
export interface Refusal {
  run_key: number;
  run_id: string;
  at: string;
  summary: string;
  result: string;
  solved: boolean;
}

export interface ActivityStep {
  step_key: number;
  run_key: number;
  run_id: string;
  case_key: number | null;
  case_id: string | null;
  bank: string | null;
  at: string;
  recorded_at: string;
  kind: string;
  summary: string;
  result: string | null;
  reason: string | null;
  documents: string[];
  evidence: string[];
  unsure: string | null;
}

export interface ActivityAiCall {
  call_key: number;
  run_key: number | null;
  run_id: string | null;
  case_key: number | null;
  case_id: string | null;
  bank: string | null;
  at: string;
  task: string;
  model: string;
  took_ms: number;
  cost_usd: number;
  error: string | null;
}

export interface AdminCaseFreeze {
  freeze_id: string;
  bank: string;
  account_id: string;
  amount: number;
  kind: string;
  status: string;
  basis: string;
}

export interface AdminCaseBrief {
  case_key: number;
  run_key: number;
  run_id: string;
  case_id: string;
  bank: string;
  kind: string;
  outcome: string | null;
  stolen_amount: number | null;
  frozen_amount: number;
  customer_name: string | null;
  customer_wrote: string | null;
  message_to_caller: string | null;
  report_to_bank: string | null;
  files: CaseFile[];
  freezes: AdminCaseFreeze[];
}

export interface AdminActivity {
  recent_steps: ActivityStep[];
  recent_ai_calls: ActivityAiCall[];
  recent_cases: AdminCaseBrief[];
}

export interface BankConnection {
  bank: string;
  name: string;
  connected: boolean;
  joining: boolean;
  connected_at: string | null;
}

export interface CrossBankLink {
  from_bank: string;
  to_bank: string;
  cases: number;
  freezes: number;
  frozen_amount: number;
  moved_amount: number;
}

export interface RunNetwork {
  run_key: number;
  run_id: string;
  status: string;
  banks: BankConnection[];
  links: CrossBankLink[];
}

export interface AdminFailures {
  events: {
    run_key: number;
    run_id: string;
    n: number;
    kind: string;
    at: string;
    attempts: number;
    handled: boolean;
    error: string;
  }[];
  llm_errors: {
    call_key: number;
    run_key: number | null;
    run_id: string | null;
    task: string;
    model: string;
    error: string;
    called_at: string;
  }[];
}

export interface AdminCosts {
  total_cost_usd: number;
  total_calls: number;
  unassigned_cost_usd: number;
  by_model: { model: string; calls: number; cost_usd: number }[];
  by_case: {
    case_key: number;
    run_key: number;
    run_id: string;
    case_id: string;
    bank: string;
    calls: number;
    cost_usd: number;
  }[];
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
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new ApiError(response.status, "The server sent an unreadable response.");
  }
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
