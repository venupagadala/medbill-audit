"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState, useTransition } from "react";
import type { Sample } from "@/lib/api/client";
import { focusContent, SAMPLE_AREA_ID } from "@/lib/focus";
import { openSample, type OpenResult } from "@/lib/open-sample";
import { forgetToken } from "@/lib/session";
import { LOADING_SAMPLE } from "@/lib/words";
import { WakingNotice } from "./waking-notice";

type Problem = Extract<OpenResult, { problem: string }>["problem"];

const PROBLEMS: Record<Problem, string> = {
  case_limit_reached:
    "You have opened as many bills as one private session allows. Start a new session to continue. The bills you opened before will no longer be available.",
  too_many_requests: "You have opened many bills today. Please come back tomorrow.",
  unreachable:
    "The bill could not be opened because the service did not answer. It may still be waking up. Wait a minute, then try again.",
};

/** What the home page offers to open. `samples` is missing when the list did not arrive. */
export function Samples({ apiUrl, samples }: { apiUrl: string; samples: Sample[] | undefined }) {
  const router = useRouter();
  const [isRetrying, startRetry] = useTransition();
  const [hasRetried, setHasRetried] = useState(false);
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

  function tryAgain() {
    focusContent(SAMPLE_AREA_ID);
    setHasRetried(true);
    startRetry(() => router.refresh());
  }

  return (
    <>
      {/* Stays in the page, so that a screen reader hears what arrives in it. */}
      <div role="status">
        {isRetrying ? (
          <p className="flex min-h-11 items-center">{LOADING_SAMPLE}</p>
        ) : (
          hasRetried && (
            <p className="sr-only">{samples?.map(({ title }) => title).join(", ")}</p>
          )
        )}
      </div>
      {isRetrying ? (
        <WakingNotice takesNoSpaceUntilShown />
      ) : !samples ? (
        <>
          <p role="alert" className="max-w-[38rem]">
            The sample bill could not be loaded because the service did not answer. It may
            still be waking up. Wait a minute, then try again.
          </p>
          <button type="button" className="button mt-3" onClick={tryAgain}>
            Try again
          </button>
        </>
      ) : samples.length === 0 ? (
        <p>There is no sample bill to open right now. Please come back later.</p>
      ) : (
        <ul className="divide-y divide-rule">
          {samples.map((sample, index) => (
            <SampleRow
              key={sample.id}
              sample={sample}
              buttonClass={index === 0 ? "button" : "button-quiet"}
              isOpening={openingId === sample.id}
              isDisabled={openingId !== undefined}
              problem={failed?.sampleId === sample.id ? failed.problem : undefined}
              onOpen={() => void open(sample.id)}
            />
          ))}
        </ul>
      )}
    </>
  );
}

/**
 * Leads back to the sample. A plain "#" link would add a history entry that the
 * router ignores on Back, and the router's link does not move the focus.
 */
export function SampleLink({ className }: { className: string }) {
  return (
    <Link
      href={`#${SAMPLE_AREA_ID}`}
      className={className}
      onNavigate={() => {
        focusContent(SAMPLE_AREA_ID);
        // The router does not scroll when the address already ends in this "#".
        document.getElementById(SAMPLE_AREA_ID)?.scrollIntoView();
      }}
    >
      Go to the sample bill
    </Link>
  );
}

function SampleRow({
  sample: { title, description },
  buttonClass,
  isOpening,
  isDisabled,
  problem,
  onOpen,
}: {
  sample: Sample;
  buttonClass: string;
  isOpening: boolean;
  isDisabled: boolean;
  problem: Problem | undefined;
  onOpen: () => void;
}) {
  const openButton = useRef<HTMLButtonElement>(null);
  const label = isOpening ? "Opening the bill…" : "Check this sample bill";

  function openInNewSession() {
    openButton.current?.focus();
    forgetToken();
    onOpen();
  }

  return (
    <li className="py-4 first:pt-0 last:pb-0">
      {/* aria-disabled keeps the focus here while the bill opens. */}
      <button
        ref={openButton}
        type="button"
        className={buttonClass}
        aria-disabled={isDisabled}
        aria-label={`${label}: ${title}`}
        onClick={onOpen}
      >
        {label}
      </button>
      {isOpening && <WakingNotice takesNoSpaceUntilShown />}
      <div role="alert">
        {problem && <p className="mt-3 max-w-[38rem]">{PROBLEMS[problem]}</p>}
      </div>
      {problem === "case_limit_reached" && (
        <button type="button" className="button-quiet mt-3" onClick={openInNewSession}>
          Start a new session
        </button>
      )}
      <p className="mt-3 max-w-[38rem] text-[0.9375rem] wrap-anywhere text-muted">
        <strong className="font-semibold text-ink">{title}.</strong> {description}
      </p>
    </li>
  );
}
