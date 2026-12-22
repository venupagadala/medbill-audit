"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { openSample, type OpenResult } from "@/lib/open-sample";
import { forgetToken } from "@/lib/session";
import { WakingNotice } from "./waking-notice";

type Problem = Extract<OpenResult, { problem: string }>["problem"];

const PROBLEMS: Record<Problem, string> = {
  case_limit_reached:
    "You have opened as many bills as one private session allows. Start a new session to continue. The bills you opened before will no longer be available.",
  too_many_requests: "You have opened many bills today. Please come back tomorrow.",
  unreachable:
    "The bill could not be opened because the service did not answer. It may still be waking up. Wait a minute, then try again.",
};

export function OpenSample({
  apiUrl,
  sampleId,
  title,
}: {
  apiUrl: string;
  sampleId: string;
  title: string;
}) {
  const router = useRouter();
  const [isOpening, setIsOpening] = useState(false);
  const [problem, setProblem] = useState<Problem>();

  async function open() {
    if (isOpening) return;
    setIsOpening(true);
    setProblem(undefined);
    const result = await openSample(apiUrl, sampleId);
    if ("caseId" in result) {
      router.push(`/cases/${result.caseId}`);
      return; // stays busy until the case page replaces this one
    }
    setProblem(result.problem);
    setIsOpening(false);
  }

  function openInNewSession() {
    forgetToken();
    void open();
  }

  return (
    <div>
      {/* aria-disabled keeps the focus here while the bill opens. */}
      <button type="button" className="button" aria-disabled={isOpening} onClick={open}>
        {isOpening ? "Opening the bill…" : "Check this bill"}
        <span className="sr-only">: {title}</span>
      </button>
      {isOpening && <WakingNotice />}
      <div role="alert">
        {problem && <p className="mt-3 max-w-prose">{PROBLEMS[problem]}</p>}
      </div>
      {problem === "case_limit_reached" && (
        <button type="button" className="button-quiet mt-3" onClick={openInNewSession}>
          Start a new session
        </button>
      )}
    </div>
  );
}
