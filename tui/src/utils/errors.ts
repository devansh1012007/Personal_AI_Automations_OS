/**
 * Actionable error categorization & diagnostics (UX Engineering Handbook §15).
 */

export type ErrorCategory =
  | "network"
  | "rate_limit"
  | "timeout"
  | "auth"
  | "context_overflow"
  | "tool_failure"
  | "conflict"
  | "unknown";

export interface ErrorDetails {
  category: ErrorCategory;
  operation?: string;
  exitCode?: number;
  location?: string;
  cause: string;
  impact: string;
  suggestedActions: string[];
  raw: string;
}

interface StatusLikeError {
  status?: number;
  name?: string;
  message?: string;
  body?: string;
}

export function classifyError(
  err: unknown,
  operation?: string,
): ErrorDetails {
  const obj = (typeof err === "object" && err !== null ? err : {}) as StatusLikeError;
  const status = typeof obj.status === "number" ? obj.status : undefined;
  const name = typeof obj.name === "string" ? obj.name : "";
  const raw =
    err instanceof Error
      ? err.message
      : typeof err === "string"
        ? err
        : String(err);
  const lower = `${raw} ${obj.body ?? ""}`.toLowerCase();

  if (status === 401 || status === 403 || lower.includes("unauthorized") || lower.includes("invalid api key") || lower.includes("bad credentials")) {
    return {
      category: "auth",
      operation,
      cause: "Authentication or provider credentials were rejected.",
      impact: "The request could not be authorized.",
      suggestedActions: ["Switch Model", "Open /settings", "Retry"],
      raw,
    };
  }

  if (status === 429 || lower.includes("rate limit") || lower.includes("too many requests")) {
    return {
      category: "rate_limit",
      operation,
      cause: "Provider rate limit reached.",
      impact: "Execution is paused until quota resets or another model is used.",
      suggestedActions: ["Retry", "Switch Model"],
      raw,
    };
  }

  if (status === 409 || lower.includes("conflict") || lower.includes("already cleared") || lower.includes("already resolved")) {
    return {
      category: "conflict",
      operation,
      cause: "The target resource or approval gate was already updated elsewhere.",
      impact: "The local view was stale and has been refreshed.",
      suggestedActions: ["Refresh", "Dismiss"],
      raw,
    };
  }

  if (
    lower.includes("context length") ||
    lower.includes("maximum context") ||
    lower.includes("context window") ||
    lower.includes("token limit") ||
    lower.includes("too many tokens")
  ) {
    return {
      category: "context_overflow",
      operation,
      cause: "Conversation exceeded the model's context window.",
      impact: "The model could not process the prompt without compaction.",
      suggestedActions: ["Compact Context", "Switch Model", "Retry"],
      raw,
    };
  }

  if (
    name === "AbortError" ||
    status === 408 ||
    status === 504 ||
    lower.includes("timed out") ||
    lower.includes("timeout")
  ) {
    return {
      category: "timeout",
      operation,
      cause: "The operation exceeded its time limit.",
      impact: "No final output was received before timeout.",
      suggestedActions: ["Retry", "Inspect"],
      raw,
    };
  }

  if (
    lower.includes("econnrefused") ||
    lower.includes("enotfound") ||
    lower.includes("fetch failed") ||
    lower.includes("network") ||
    lower.includes("socket") ||
    status === 502 ||
    status === 503
  ) {
    return {
      category: "network",
      operation,
      cause: "Unable to reach the control plane or upstream provider.",
      impact: "The operation did not complete; draft and attachments were preserved.",
      suggestedActions: ["Retry", "Inspect"],
      raw,
    };
  }

  if (lower.includes("exit code") || lower.includes("command failed") || operation?.startsWith("!")) {
    const codeMatch = /exit\s+code\s+(\d+)/i.exec(raw);
    return {
      category: "tool_failure",
      operation,
      exitCode: codeMatch ? Number(codeMatch[1]) : undefined,
      cause: "The command or tool exited with an error.",
      impact: "Inspect stderr/output before retrying.",
      suggestedActions: ["Inspect", "Retry", "Copy Error"],
      raw,
    };
  }

  return {
    category: "unknown",
    operation,
    cause: raw || "An unexpected error occurred.",
    impact: "The requested operation did not complete.",
    suggestedActions: ["Retry", "Copy Error", "Dismiss"],
    raw,
  };
}
