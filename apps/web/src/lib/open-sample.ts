import { apiClient, REQUEST_TIMEOUT_MS } from "./api/client";
import { forgetToken, readToken, saveToken } from "./session";

export type OpenResult =
  | { caseId: string }
  | { problem: "case_limit_reached" | "too_many_requests" | "visits_limited" | "unreachable" };

/** Creates a case from a sample, starting a session when there is no valid one. */
export async function openSample(baseUrl: string, sampleId: string): Promise<OpenResult> {
  const signal = AbortSignal.timeout(REQUEST_TIMEOUT_MS);
  try {
    const savedToken = readToken();
    if (savedToken) {
      const result = await createCase(baseUrl, savedToken, sampleId, signal);
      if (result !== "unauthorized") return result;
      forgetToken();
    }
    const { data: session, error } = await apiClient(baseUrl).POST("/v1/sessions", { signal });
    if (!session) {
      // The same code for a new case means the daily limit on changes, which has its own message.
      return { problem: error?.code === "too_many_requests" ? "visits_limited" : "unreachable" };
    }
    saveToken(session.token);
    const result = await createCase(baseUrl, session.token, sampleId, signal);
    return result === "unauthorized" ? { problem: "unreachable" } : result;
  } catch {
    // fetch rejects only when there was no answer: offline, refused or timed out.
    return { problem: "unreachable" };
  }
}

async function createCase(
  baseUrl: string,
  token: string,
  sampleId: string,
  signal: AbortSignal,
): Promise<OpenResult | "unauthorized"> {
  const { data, error, response } = await apiClient(baseUrl, token).POST("/v1/cases", {
    body: { sampleId },
    signal,
  });
  if (data) return { caseId: data.id };
  if (response.status === 401) return "unauthorized";
  switch (error?.code) {
    case "case_limit_reached":
    case "too_many_requests":
      return { problem: error.code };
    default:
      return { problem: "unreachable" };
  }
}
