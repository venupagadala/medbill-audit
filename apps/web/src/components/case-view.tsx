"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import type { CaseDetail } from "@/lib/api/client";
import { focusContent } from "@/lib/focus";
import { isInProgress, NOTHING_YET, watchCase, type CaseProblem } from "@/lib/watch-case";
import { describeField, resultHeadline } from "@/lib/words";
import { CaseResult } from "./case-result";
import { Documents } from "./documents";
import { unclearItemId, type MarkedItem, type Selection } from "./marks";
import { Message } from "./message";
import { WakingNotice } from "./waking-notice";

export function CaseView({ apiUrl, caseId }: { apiUrl: string; caseId: string }) {
  const [watched, setWatched] = useState(NOTHING_YET);
  const [attempt, setAttempt] = useState(0);
  const [selection, setSelection] = useState<Selection>();

  useEffect(() => watchCase(apiUrl, caseId, setWatched), [apiUrl, caseId, attempt]);

  function tryAgain() {
    focusContent();
    setWatched((current) => ({ ...current, problem: undefined }));
    setAttempt(attempt + 1);
  }

  function endSession() {
    focusContent();
    setWatched((current) => ({ ...current, problem: "session_expired" }));
  }

  const { detail, events, retrying, problem } = watched;
  const items = useMemo(() => markedItems(detail), [detail]);

  if (problem) return <ProblemPage problem={problem} onTryAgain={tryAgain} />;
  if (!detail) {
    return (
      <Message title="Opening your bill">
        <div>
          <p>{retrying ? "No answer yet. Trying again…" : "This usually takes a few seconds."}</p>
          <WakingNotice />
        </div>
      </Message>
    );
  }

  const selected = items.findIndex((item) => item.id === selection?.itemId);
  return (
    <main className="mx-auto max-w-[88rem] pb-20 wide:px-8">
      <title>{`${headline(detail)} | medbill-audit`}</title>
      <div className="px-5 pt-7 pb-6 wide:px-0 wide:pt-9">
        <p className="text-muted">{detail.case.title}</p>
        <h1 className="page-title mt-1">{headline(detail)}</h1>
        {/* Tells a screen reader about progress and about what a choice did. */}
        <p role="status" className="sr-only">
          {selected < 0
            ? headline(detail)
            : `Note ${selected + 1} chosen. Places marked on the documents: ${items[selected].evidence.length}.`}
        </p>
      </div>
      <div className="wide:grid wide:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)] wide:items-start wide:gap-10">
        <Documents
          apiUrl={apiUrl}
          caseId={caseId}
          files={detail.documents}
          items={items}
          selection={selection}
          onSelect={setSelection}
          onSessionExpired={endSession}
        />
        <div className="px-5 pt-7 wrap-anywhere wide:px-0 wide:pt-0">
          <CaseResult
            detail={detail}
            events={events}
            retrying={retrying}
            selection={selection}
            onSelect={setSelection}
          />
        </div>
      </div>
    </main>
  );
}

function headline({ case: { status }, audit }: CaseDetail): string {
  switch (status) {
    case "queued":
      return "Waiting to be read";
    case "extracting":
      return "Reading your documents";
    case "checking":
      return "Looking for possible errors";
    case "needs_review":
      return "Some of this bill could not be read clearly";
    case "not_itemized":
      return "This bill does not list its charges";
    case "failed":
      return "This bill could not be checked";
    case "ready":
    case "disputing":
    case "closed":
      return audit ? resultHeadline(audit) : "There are no results for this bill";
  }
}

/** What gets a numbered mark on the page: exactly what the notes beside it explain. */
function markedItems(detail: CaseDetail | undefined): MarkedItem[] {
  if (!detail) return [];
  const { status } = detail.case;
  if (status === "needs_review") {
    return (detail.unclearFields ?? []).map(({ path, evidence }, index) => ({
      id: unclearItemId(index),
      name: `Unclear value: ${describeField(path)}`,
      evidence: evidence ? [evidence] : [],
    }));
  }
  // A failed or restarted case can still hold the results of an earlier attempt.
  if (status === "failed" || status === "not_itemized" || isInProgress(status)) return [];
  return (detail.audit?.findings ?? []).map(({ id, title, evidence }) => ({
    id,
    name: `Possible error: ${title}`,
    evidence,
  }));
}

const PROBLEMS: Record<CaseProblem, { title: string; text: string }> = {
  session_expired: {
    title: "Your private session has ended",
    text: "For privacy, a bill can be seen only in the browser tab that opened it, and for at most 7 days. The samples are still here, so you can open one again.",
  },
  not_found: {
    title: "This bill is not available",
    text: "It may have been deleted, or the address may be incomplete. You can open a sample again.",
  },
  unreachable: {
    title: "The service is not answering",
    text: "We tried for about a minute. Your bill is not lost. Check your internet connection, wait a moment, then try again.",
  },
};

function ProblemPage({ problem, onTryAgain }: { problem: CaseProblem; onTryAgain: () => void }) {
  const { title, text } = PROBLEMS[problem];
  return (
    <Message title={title}>
      <p role="alert">{text}</p>
      {problem === "unreachable" ? (
        <button type="button" className="button" onClick={onTryAgain}>
          Try again
        </button>
      ) : (
        <Link href="/" className="button">
          See the sample bills
        </Link>
      )}
    </Message>
  );
}
