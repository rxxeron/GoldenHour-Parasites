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

export function post(path: string, body?: object): Promise<void> {
  return send("POST", path, body);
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
