"use client";

import { useEffect, useRef } from "react";
import type { CaseDetail, Finding, UnclearField } from "@/lib/api/client";
import { CHECKS, CONFIDENCE, describeEvidence, describeField, money } from "@/lib/words";
import type { Selection } from "./marks";

type NoteProps = {
  number: number;
  selection: Selection | undefined;
  onSelect: (selection: Selection) => void;
};

export function FindingNote({
  finding,
  detail,
  ...note
}: { finding: Finding; detail: CaseDetail } & NoteProps) {
  const select = (evidenceIndex: number) =>
    note.onSelect({ itemId: finding.id, evidenceIndex, focus: "evidence" });

  return (
    <Note itemId={finding.id} title={finding.title} kind={CHECKS[finding.check].finding} {...note}>
      <p className="mt-2">{finding.explanation}</p>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
        <dt className="text-muted">In question</dt>
        <dd className="font-semibold tabular-nums">
          {finding.amountCents === undefined ? "Amount not known" : money(finding.amountCents)}
        </dd>
        <dt className="text-muted">How sure we are</dt>
        <dd>{CONFIDENCE[finding.confidence]}</dd>
      </dl>
      <h4 className="mt-4 text-sm text-muted">Where to look</h4>
      <ul className="mt-1">
        {finding.evidence.map((evidence, index) => {
          const { label, details, amountCents } = describeEvidence(detail, evidence);
          return (
            <li key={index}>
              <button type="button" className="evidence-link" onClick={() => select(index)}>
                <span>
                  <span className="underline underline-offset-4">{label}</span>
                  <span className="block text-sm text-muted">{details}</span>
                </span>
                {amountCents !== undefined && (
                  <span className="shrink-0 tabular-nums">{money(amountCents)}</span>
                )}
              </button>
            </li>
          );
        })}
      </ul>
    </Note>
  );
}

export function UnclearNote({
  field,
  ...note
}: { itemId: string; field: UnclearField } & NoteProps) {
  return (
    <Note title={describeField(field.path)} kind="Unclear value" {...note}>
      <p className="mt-2">{field.reason}</p>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4">
        <dt className="text-muted">What we read</dt>
        <dd className="font-semibold">{field.value ?? "Nothing we could use"}</dd>
      </dl>
    </Note>
  );
}

function Note({
  itemId,
  number,
  kind,
  title,
  selection,
  onSelect,
  children,
}: {
  itemId: string;
  kind: string;
  title: string;
  children: React.ReactNode;
} & NoteProps) {
  const button = useRef<HTMLButtonElement>(null);
  const isSelected = selection?.itemId === itemId;

  useEffect(() => {
    if (selection?.itemId === itemId && selection.focus === "note") button.current?.focus();
  }, [selection, itemId]);

  return (
    <li className="note" data-selected={isSelected || undefined}>
      <span className="badge size-6" aria-hidden="true">
        {number}
      </span>
      <div className="min-w-0">
        <p className="text-sm text-muted">{kind}</p>
        <h3 className="text-lg leading-snug font-semibold">
          <button
            ref={button}
            type="button"
            className="note-title"
            aria-current={isSelected || undefined}
            onClick={() => onSelect({ itemId, evidenceIndex: 0, focus: "stay" })}
          >
            {title}
          </button>
        </h3>
        {children}
      </div>
    </li>
  );
}
