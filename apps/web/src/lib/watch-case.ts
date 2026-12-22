import {
  apiClient,
  REQUEST_TIMEOUT_MS,
  type CaseDetail,
  type CaseEvent,
  type CaseStatus,
} from "./api/client";
import { readToken } from "./session";

export type CaseProblem = "session_expired" | "not_found" | "unreachable";

export type WatchedCase = {
  detail?: CaseDetail;
  events: CaseEvent[];
  /** The last request failed and another will follow. */
  retrying: boolean;
  /** Set when watching has stopped without an answer. */
  problem?: CaseProblem;
};

export const NOTHING_YET: WatchedCase = { events: [], retrying: false };

const IN_PROGRESS: CaseStatus[] = ["queued", "extracting", "checking"];
const FIRST_POLL_MS = 1_000;
const POLL_GROWTH = 1.5;
const MAX_POLL_MS = 15_000;
// Together a minute, the time a sleeping service needs to start.
const RETRY_DELAYS_MS = [2_000, 4_000, 8_000, 16_000, 30_000];

export function isInProgress(status: CaseStatus): boolean {
  return IN_PROGRESS.includes(status);
}

/**
 * Asks for the case until it is finished, one request at a time and less and less
 * often. It makes no requests while the tab is hidden. Returns a stop function.
 */
export function watchCase(
  baseUrl: string,
  caseId: string,
  onChange: (state: WatchedCase) => void,
): () => void {
  const stop = new AbortController();
  void watch(baseUrl, caseId, onChange, stop.signal);
  return () => stop.abort();
}

async function watch(
  baseUrl: string,
  caseId: string,
  onChange: (state: WatchedCase) => void,
  stopped: AbortSignal,
) {
  let state = NOTHING_YET;
  let pollDelay = FIRST_POLL_MS;
  let failures = 0;
  const update = (change: Partial<WatchedCase>) => {
    state = { ...state, ...change };
    onChange(state);
  };

  while (true) {
    await untilVisible(stopped);
    if (stopped.aborted) return;
    const answer = await requestCase(baseUrl, caseId, state.events.at(-1)?.id ?? 0, stopped);
    if (stopped.aborted) return;

    if (answer === "session_expired" || answer === "not_found") {
      update({ problem: answer, retrying: false });
      return;
    }
    if (answer === "no_answer") {
      if (failures === RETRY_DELAYS_MS.length) {
        update({ problem: "unreachable", retrying: false });
        return;
      }
      update({ retrying: true });
      await wait(RETRY_DELAYS_MS[failures++], stopped);
      continue;
    }

    failures = 0;
    update({
      detail: answer.detail,
      events: [...state.events, ...answer.events],
      retrying: false,
    });
    if (!isInProgress(answer.detail.case.status)) return;
    await wait(pollDelay, stopped);
    pollDelay = Math.min(pollDelay * POLL_GROWTH, MAX_POLL_MS);
  }
}

type Answer =
  | { detail: CaseDetail; events: CaseEvent[] }
  | "session_expired"
  | "not_found"
  | "no_answer";

async function requestCase(
  baseUrl: string,
  caseId: string,
  after: number,
  stopped: AbortSignal,
): Promise<Answer> {
  const token = readToken();
  if (!token) return "session_expired";

  const api = apiClient(baseUrl, token);
  const signal = AbortSignal.any([stopped, AbortSignal.timeout(REQUEST_TIMEOUT_MS)]);
  const path = { caseId };
  try {
    const [found, progress] = await Promise.all([
      api.GET("/v1/cases/{caseId}", { params: { path }, signal }),
      api.GET("/v1/cases/{caseId}/events", { params: { path, query: { after } }, signal }),
    ]);
    if (found.data && progress.data) {
      return { detail: found.data, events: progress.data.events };
    }
    const status = found.data ? progress.response.status : found.response.status;
    if (status === 401) return "session_expired";
    // 400 means the address holds something that is not a case ID.
    if (status === 404 || status === 400) return "not_found";
    return "no_answer";
  } catch {
    // fetch rejects only when there was no answer: offline, refused, timed out or stopped.
    return "no_answer";
  }
}

function untilVisible(stopped: AbortSignal): Promise<void> {
  if (!document.hidden) return Promise.resolve();
  return new Promise((resolve) => {
    const settled = new AbortController();
    const settle = () => {
      if (document.hidden && !stopped.aborted) return;
      settled.abort();
      resolve();
    };
    document.addEventListener("visibilitychange", settle, { signal: settled.signal });
    stopped.addEventListener("abort", settle, { signal: settled.signal });
  });
}

function wait(milliseconds: number, stopped: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (stopped.aborted) return resolve();
    const finish = () => {
      clearTimeout(timer);
      stopped.removeEventListener("abort", finish);
      resolve();
    };
    const timer = setTimeout(finish, milliseconds);
    stopped.addEventListener("abort", finish);
  });
}
