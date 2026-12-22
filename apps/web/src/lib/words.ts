import type { AuditResult, CaseDetail, CheckName, DocumentKind, Evidence, Finding } from "./api/client";

const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const longDate = new Intl.DateTimeFormat("en-US", { dateStyle: "medium", timeZone: "UTC" });

export function money(cents: number): string {
  return dollars.format(cents / 100);
}

export const LOADING_SAMPLE = "Loading the sample bill…";

export const WAKING =
  "The service sleeps when nobody is using it and may be waking up. That takes about a minute. You do not need to do anything.";

export const DOCUMENT_NAMES: Record<DocumentKind, string> = {
  bill: "Hospital bill",
  eob: "Insurance statement",
};

/** What each check looks for, and how its findings are introduced. */
export const CHECKS: Record<CheckName, { name: string; finding: string }> = {
  duplicate_charge: {
    name: "The same charge listed twice",
    finding: "Possible duplicate charge",
  },
  eob_mismatch: {
    name: "Differences between the bill and the insurance statement",
    finding: "Possible mismatch with your insurance",
  },
  high_price: {
    name: "Prices far above a reference price",
    finding: "Possible high price",
  },
  code_conflict: {
    name: "Billing codes that should not appear together",
    finding: "Possible code conflict",
  },
};

export const CONFIDENCE: Record<Finding["confidence"], string> = {
  high: "High. The documents show this clearly.",
  medium: "Medium. It is worth asking about.",
  low: "Low. There may be a good reason for it.",
};

export function countPossibleErrors(count: number): string {
  return count === 1 ? "1 possible error" : `${count} possible errors`;
}

export function resultHeadline({ checks, findings }: AuditResult): string {
  if (findings.length > 0) return `${countPossibleErrors(findings.length)} to ask about`;
  if (checks.every((check) => check.status === "not_run")) return "None of the checks could run";
  return "The checks that ran found nothing to question";
}

export type EvidenceText = { label: string; details: string; amountCents?: number };

/** Says in words what an evidence box marks, so nobody has to read it off the page. */
export function describeEvidence({ bill, eob }: CaseDetail, evidence: Evidence): EvidenceText {
  const document = DOCUMENT_NAMES[evidence.document];
  if (evidence.document === "bill") {
    const line = bill?.lines.find((line) => isSameArea(line.evidence, evidence));
    if (line) {
      return {
        label: line.description ?? "Charge",
        details: [document, line.code, line.modifiers?.join(" "), when(line.serviceDate, line.serviceTime)]
          .filter(Boolean)
          .join(", "),
        amountCents: line.chargeCents,
      };
    }
    if (isSameArea(bill?.totals.patientDueEvidence, evidence)) {
      return { label: "Amount you owe", details: document, amountCents: bill?.totals.patientDueCents };
    }
  } else {
    const line = eob?.lines.find((line) => isSameArea(line.evidence, evidence));
    if (line) {
      return {
        label: line.description ?? "Service",
        details: [document, when(line.serviceDate), "amount billed"].filter(Boolean).join(", "),
        amountCents: line.billedCents,
      };
    }
    if (isSameArea(eob?.patientOwesEvidence, evidence)) {
      return { label: "Total you owe", details: document, amountCents: eob?.patientOwesCents };
    }
  }
  return { label: "Marked place", details: `${document}, page ${evidence.page}` };
}

export function isSameArea(a: Evidence | undefined, b: Evidence): boolean {
  return (
    a?.document === b.document &&
    a.page === b.page &&
    a.box.x0 === b.box.x0 &&
    a.box.y0 === b.box.y0 &&
    a.box.x1 === b.box.x1 &&
    a.box.y1 === b.box.y1
  );
}

function when(date?: string, time?: string): string | undefined {
  if (!date) return time;
  const day = longDate.format(new Date(`${date}T00:00:00Z`));
  return time ? `${day} at ${time}` : day;
}

const FIELD_NAMES: Record<string, string> = {
  provider: "provider name",
  accountNumber: "account number",
  statementDate: "statement date",
  plan: "plan name",
  claimNumber: "claim number",
  serviceDate: "date of service",
  serviceTime: "time of service",
  code: "billing code",
  modifiers: "code modifier",
  description: "description",
  units: "number of units",
  chargeCents: "charge",
  billedCents: "amount billed",
  allowedCents: "amount allowed",
  planPaidCents: "amount the plan paid",
  patientOwesCents: "amount you owe",
  chargesCents: "total charges",
  adjustmentsCents: "adjustments",
  insurancePaidCents: "amount insurance paid",
  patientDueCents: "amount you owe",
};

/** Turns a JSON Pointer such as /bill/lines/0/chargeCents into plain words. */
export function describeField(path: string): string {
  const [, document, ...rest] = path.split("/");
  const place = document === "eob" ? DOCUMENT_NAMES.eob : DOCUMENT_NAMES.bill;
  // "-" stands for printed lines that are not in the list.
  if (rest[0] === "lines" && rest[1] === "-") return `${place}: some printed lines were left out`;
  const field = FIELD_NAMES[rest.at(-1) ?? ""] ?? "a value";
  return rest[0] === "lines" ? `${place}, line ${Number(rest[1]) + 1}: ${field}` : `${place}: ${field}`;
}
