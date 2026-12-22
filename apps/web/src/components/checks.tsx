import type { AuditResult } from "@/lib/api/client";
import { CHECKS } from "@/lib/words";

type CheckRun = AuditResult["checks"][number];

const RESULTS: Record<CheckRun["status"], string> = {
  completed: "Checked",
  partial: "Partly checked",
  not_run: "Not checked",
};

export function Checks({ checks }: { checks: CheckRun[] }) {
  return (
    <section aria-labelledby="checks" className="mt-10">
      <h2 id="checks" className="section-title">
        What was checked
      </h2>
      <p className="mt-2 text-muted">
        Anything not on this list was not checked, so the bill can contain other
        mistakes.
      </p>
      <dl className="mt-5 divide-y divide-rule border-y border-rule">
        {checks.map(({ check, status, reason }) => (
          <div key={check} className="py-3 sm:grid sm:grid-cols-[1fr_9rem] sm:gap-x-4">
            <dt>{CHECKS[check].name}</dt>
            <dd className={`sm:text-right ${status === "completed" ? "text-muted" : "font-semibold"}`}>
              {RESULTS[status]}
            </dd>
            {status !== "completed" && (
              <dd className="mt-1 text-muted sm:col-span-2">
                {reason ?? "No reason was given."}
              </dd>
            )}
          </div>
        ))}
      </dl>
    </section>
  );
}
