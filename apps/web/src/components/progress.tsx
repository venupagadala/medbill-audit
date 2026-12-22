import type { CaseEvent, CaseStatus } from "@/lib/api/client";
import { WakingNotice } from "./waking-notice";

const STAGES: { status: CaseStatus; name: string }[] = [
  { status: "queued", name: "Wait for the reading service" },
  { status: "extracting", name: "Read the documents" },
  { status: "checking", name: "Look for possible errors" },
];

export function Progress({
  status,
  events,
  retrying,
}: {
  status: CaseStatus;
  events: CaseEvent[];
  retrying: boolean;
}) {
  const current = STAGES.findIndex((stage) => stage.status === status);

  return (
    <section aria-labelledby="progress">
      <h2 id="progress" className="section-title">
        Progress
      </h2>
      <p className="mt-2 text-muted">
        You can read the documents while you wait. This page updates by itself.
      </p>
      <ol className="mt-5 space-y-3">
        {STAGES.map(({ name }, index) => (
          <li
            key={name}
            aria-current={index === current ? "step" : undefined}
            className={index === current ? "font-semibold" : "text-muted"}
          >
            <span className="inline-block w-20 text-sm">{stageLabel(index, current)}</span>
            {name}
          </li>
        ))}
      </ol>
      {status === "queued" && <WakingNotice />}
      <p role="status">{retrying && "The service did not answer. Trying again…"}</p>
      {events.length > 0 && (
        <>
          <h3 className="mt-8 font-semibold">So far</h3>
          <ul className="mt-2 space-y-1 text-muted">
            {events.map((event) => (
              <li key={event.id}>{event.message}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function stageLabel(index: number, current: number): string {
  if (index < current) return "Done";
  return index === current ? "Now" : "Next";
}
