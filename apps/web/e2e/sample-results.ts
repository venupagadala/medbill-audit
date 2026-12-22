import { readFileSync } from "node:fs";
import type { components } from "../src/lib/api/schema";

type Schemas = components["schemas"];
type AuditResult = Schemas["AuditResult"];
type Finding = Schemas["Finding"];

function readSample<T>(file: string): T {
  const path = `${__dirname}/../../../data/samples/er-001/${file}`;
  return JSON.parse(readFileSync(path, "utf8"));
}

/** What the app's own checks found, as the opened sample shows it. */
export const saved = readSample<{ audit: Schemas["AuditResult"] }>("results.json").audit;
export const source = readSample<{ bill: Schemas["Bill"] }>("source.json");
export const bill = readSample<Schemas["Bill"]>("bill.json");
export const eob = readSample<Schemas["Eob"]>("eob.json");
const expected = readSample<{
  findings: Pick<Finding, "check" | "lineIds" | "amountCents">[];
}>("expected.json");

// The wording the AI service will write. Which findings there are comes from the answer key.
const WORDING: Record<Finding["check"], Pick<Finding, "title" | "explanation" | "confidence">> = {
  duplicate_charge: {
    title: "The same chest image is listed twice",
    explanation:
      "Both lines have the same code, date, time and price. Your insurance statement allows $0.00 for the second one. It may have been entered twice by mistake.",
    confidence: "high",
  },
  code_conflict: {
    title: "The electrolyte test may already be part of the blood panel",
    explanation:
      "The fictional rules say that the metabolic blood panel includes the single electrolyte test, so the two are not normally billed together.",
    confidence: "medium",
  },
  high_price: {
    title: "The first hour of IV fluid costs more than expected",
    explanation:
      "The charge is far above the fictional reference price for this service. Hospitals set their own prices, so this may be allowed.",
    confidence: "low",
  },
  eob_mismatch: {
    title: "The bill asks for more than your insurance says you owe",
    explanation:
      "The hospital asks you to pay $652.00. Your insurance statement says that you owe $412.00, a difference of $240.00.",
    confidence: "high",
  },
};

const lines = [...bill.lines, ...eob.lines];

export const findings: Finding[] = expected.findings.map((finding, index) => ({
  ...finding,
  ...WORDING[finding.check],
  id: `finding-${index + 1}`,
  // A difference in totals relies on no line; its evidence is the two totals.
  evidence:
    finding.lineIds.length > 0
      ? finding.lineIds.map((id) => lines.find((line) => line.id === id)!.evidence)
      : [bill.totals.patientDueEvidence!, eob.patientOwesEvidence!],
}));

export const allChecksCompleted: AuditResult["checks"] = (
  ["duplicate_charge", "eob_mismatch", "high_price", "code_conflict"] as const
).map((check) => ({ check, status: "completed" }));

export const audit: AuditResult = {
  checks: allChecksCompleted.map((run) =>
    run.check === "high_price"
      ? { check: "high_price", status: "partial", reason: "2 of 10 charges have no reference price." }
      : run,
  ),
  findings,
};
