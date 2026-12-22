import Link from "next/link";
import type { CaseDetail, CaseEvent } from "@/lib/api/client";
import { isInProgress } from "@/lib/watch-case";
import { Checks } from "./checks";
import { unclearItemId, type Selection } from "./marks";
import { FindingNote, UnclearNote } from "./notes";
import { Progress } from "./progress";

type SelectionProps = {
  selection: Selection | undefined;
  onSelect: (selection: Selection) => void;
};

/** Everything beside the documents, which depends on how far the case is. */
export function CaseResult({
  detail,
  events,
  retrying,
  ...selectionProps
}: { detail: CaseDetail; events: CaseEvent[]; retrying: boolean } & SelectionProps) {
  const { status, failureReason } = detail.case;
  if (isInProgress(status)) {
    return <Progress status={status} events={events} retrying={retrying} />;
  }
  switch (status) {
    case "needs_review":
      return <NeedsReview detail={detail} {...selectionProps} />;
    case "not_itemized":
      return (
        <WhatNow title="Ask for an itemized bill">
          <p>
            It shows only totals, so there are no separate charges to check. The
            checks did not run, which does not mean the bill is right.
          </p>
          <p>
            Call or write to the hospital’s billing office and ask for an{" "}
            <strong className="font-semibold">itemized bill</strong>. It should
            show the date, billing code, number of units and price of every
            service.
          </p>
        </WhatNow>
      );
    case "failed":
      return (
        <WhatNow title="Open the sample again">
          {failureReason && <p>{failureReason}</p>}
          <p>
            Something went wrong on our side, not with the bill. You can still read
            the documents here. To have them checked, open the sample again.
          </p>
        </WhatNow>
      );
    default:
      return detail.audit ? (
        <Findings detail={detail} audit={detail.audit} {...selectionProps} />
      ) : (
        <WhatNow title="Open the sample again">
          <p>
            The checks left no results for this bill, so we cannot say anything
            about it. To have it checked, open the sample again.
          </p>
        </WhatNow>
      );
  }
}

function Findings({
  detail,
  audit,
  selection,
  onSelect,
}: { detail: CaseDetail; audit: NonNullable<CaseDetail["audit"]> } & SelectionProps) {
  return (
    <>
      <section aria-labelledby="notes">
        <h2 id="notes" className="section-title">
          {audit.findings.length > 0 ? "What to ask about" : "What this means"}
        </h2>
        {audit.findings.length > 0 ? (
          <>
            <p className="mt-2 text-muted">
              These are possible errors, not proven ones. Choose one to see it on
              the documents, then ask the billing office to explain it.
            </p>
            <ol className="mt-5 border-t border-rule">
              {audit.findings.map((finding, index) => (
                <FindingNote
                  key={finding.id}
                  number={index + 1}
                  finding={finding}
                  detail={detail}
                  selection={selection}
                  onSelect={onSelect}
                />
              ))}
            </ol>
          </>
        ) : (
          <p className="mt-2">
            This does not mean the bill is right. The checks look for only a few
            kinds of mistakes. If a charge is for something you do not remember, ask
            the billing office about it.
          </p>
        )}
      </section>
      <Checks checks={audit.checks} />
    </>
  );
}

function NeedsReview({ detail, selection, onSelect }: { detail: CaseDetail } & SelectionProps) {
  return (
    <section aria-labelledby="notes">
      <h2 id="notes" className="section-title">
        What we are not sure about
      </h2>
      <p className="mt-2">
        We do not guess, so the checks have not run yet. Compare the values below
        with the documents. Correcting them here is not possible yet. If a value is
        hard to read for you too, ask the billing office for a clearer copy.
      </p>
      <ol className="mt-5 border-t border-rule">
        {(detail.unclearFields ?? []).map((field, index) => (
          <UnclearNote
            key={unclearItemId(index)}
            itemId={unclearItemId(index)}
            number={index + 1}
            field={field}
            selection={selection}
            onSelect={onSelect}
          />
        ))}
      </ol>
      <Link href="/" className="button-quiet mt-6">
        See the sample bills
      </Link>
    </section>
  );
}

function WhatNow({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section aria-labelledby="what-now">
      <h2 id="what-now" className="section-title">
        {title}
      </h2>
      <div className="mt-3 max-w-prose space-y-4">{children}</div>
      <Link href="/" className="button mt-6">
        See the sample bills
      </Link>
    </section>
  );
}
