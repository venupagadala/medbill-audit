"use client";

import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import type { Sample } from "@/lib/api/client";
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

export function Samples({ apiUrl, samples }: { apiUrl: string; samples: Sample[] }) {
  const router = useRouter();
  // Kept for the whole list: two bills opened at once would overwrite each
  // other's session.
  const [openingId, setOpeningId] = useState<string>();
  const [failed, setFailed] = useState<{ sampleId: string; problem: Problem }>();

  async function open(sampleId: string) {
    if (openingId) return;
    setOpeningId(sampleId);
    setFailed(undefined);
    const result = await openSample(apiUrl, sampleId);
    if ("caseId" in result) {
      router.push(`/cases/${result.caseId}`);
      return; // stays busy until the case page replaces this one
    }
    setFailed({ sampleId, problem: result.problem });
    setOpeningId(undefined);
  }

  return (
    <ul className="divide-y divide-rule">
      {samples.map((sample) => (
        <SampleRow
          key={sample.id}
          sample={sample}
          isOpening={openingId === sample.id}
          isDisabled={openingId !== undefined}
          problem={failed?.sampleId === sample.id ? failed.problem : undefined}
          onOpen={() => void open(sample.id)}
        />
      ))}
    </ul>
  );
}

function SampleRow({
  sample: { title, description },
  isOpening,
  isDisabled,
  problem,
  onOpen,
}: {
  sample: Sample;
  isOpening: boolean;
  isDisabled: boolean;
  problem: Problem | undefined;
  onOpen: () => void;
}) {
  const openButton = useRef<HTMLButtonElement>(null);

  function openInNewSession() {
    openButton.current?.focus();
    forgetToken();
    onOpen();
  }

  return (
    <li className="py-6 first:pt-0">
      <h3 className="text-lg font-semibold">{title}</h3>
      <p className="mt-1 mb-4 max-w-prose text-muted">{description}</p>
      {/* aria-disabled keeps the focus here while the bill opens. */}
      <button
        ref={openButton}
        type="button"
        className="button"
        aria-disabled={isDisabled}
        onClick={onOpen}
      >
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
    </li>
  );
}
