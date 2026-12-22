"use client";

import { useLayoutEffect, useRef, useState } from "react";
import type { DocumentFile, DocumentKind } from "@/lib/api/client";
import { DOCUMENT_NAMES } from "@/lib/words";
import type { MarkedItem, Selection } from "./marks";
import { PdfDocument } from "./pdf-document";

const SHORT_NAMES: Record<DocumentKind, string> = { bill: "Bill", eob: "Insurance" };
const ZOOM_LEVELS = [1, 1.5, 2, 3];

export function Documents({
  files,
  ...documentProps
}: {
  apiUrl: string;
  caseId: string;
  files: DocumentFile[];
  items: MarkedItem[];
  selection: Selection | undefined;
  onSelect: (selection: Selection) => void;
  onSessionExpired: () => void;
}) {
  const [zoom, setZoom] = useState(0);
  const desk = useRef<HTMLDivElement>(null);
  const previousZoom = useRef(zoom);

  // Keeps the middle of the view in the middle when the pages change size.
  useLayoutEffect(() => {
    const ratio = ZOOM_LEVELS[zoom] / ZOOM_LEVELS[previousZoom.current];
    previousZoom.current = zoom;
    if (!desk.current || ratio === 1) return;
    const { scrollLeft, scrollTop, clientWidth, clientHeight } = desk.current;
    desk.current.scrollTo(
      (scrollLeft + clientWidth / 2) * ratio - clientWidth / 2,
      (scrollTop + clientHeight / 2) * ratio - clientHeight / 2,
    );
  }, [zoom]);

  function goTo(kind: DocumentKind) {
    const page = desk.current?.querySelector(`[data-document="${kind}"]`);
    if (!desk.current || !page) return;
    const top = page.getBoundingClientRect().top - desk.current.getBoundingClientRect().top;
    desk.current.scrollBy({ top, behavior: scrollBehavior() });
  }

  return (
    <section aria-label="Documents" className="documents">
      <div className="flex items-center justify-between gap-3 border-b border-rule px-2 py-1">
        <div className="flex min-w-0" role="group" aria-label="Go to a document">
          {files.map(({ kind }) => (
            <button key={kind} type="button" className="tool" onClick={() => goTo(kind)}>
              <span className="wide:hidden">{SHORT_NAMES[kind]}</span>
              <span className="hidden wide:inline">{DOCUMENT_NAMES[kind]}</span>
            </button>
          ))}
        </div>
        <div className="flex items-center" role="group" aria-label="Page size">
          <button
            type="button"
            className="tool"
            aria-label="Smaller"
            aria-disabled={zoom === 0}
            onClick={() => setZoom(Math.max(zoom - 1, 0))}
          >
            −
          </button>
          <span className="w-11 text-center text-sm tabular-nums" aria-live="polite">
            {ZOOM_LEVELS[zoom] * 100}%
          </span>
          <button
            type="button"
            className="tool"
            aria-label="Larger"
            aria-disabled={zoom === ZOOM_LEVELS.length - 1}
            onClick={() => setZoom(Math.min(zoom + 1, ZOOM_LEVELS.length - 1))}
          >
            +
          </button>
        </div>
      </div>
      {/* Focusable, so that the arrow keys can scroll it. */}
      <div ref={desk} className="desk" tabIndex={0} role="region" aria-label="Document pages">
        <div className="pages" style={{ width: `${ZOOM_LEVELS[zoom] * 100}%` }}>
          {files.map((file) => (
            <PdfDocument key={file.kind} file={file} desk={desk} {...documentProps} />
          ))}
        </div>
      </div>
    </section>
  );
}

export function scrollBehavior(): ScrollBehavior {
  return matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
}
