"use client";

import type { PDFDocumentLoadingTask, PDFPageProxy, TextLayer } from "pdfjs-dist";
import { useEffect, useEffectEvent, useRef, useState, type RefObject } from "react";
import { apiClient, REQUEST_TIMEOUT_MS, type DocumentFile } from "@/lib/api/client";
import { readToken } from "@/lib/session";
import { DOCUMENT_NAMES } from "@/lib/words";
import type { MarkedItem, Selection } from "./marks";
import { PdfPage } from "./pdf-page";

export function PdfDocument({
  apiUrl,
  caseId,
  file: { kind, pageCount },
  onSessionExpired,
  ...pageProps
}: {
  apiUrl: string;
  caseId: string;
  file: DocumentFile;
  desk: RefObject<HTMLDivElement | null>;
  items: MarkedItem[];
  selection: Selection | undefined;
  onSelect: (selection: Selection) => void;
  onSessionExpired: () => void;
}) {
  const area = useRef<HTMLDivElement>(null);
  const [loaded, setLoaded] = useState<{ pages: PDFPageProxy[]; TextLayer: typeof TextLayer }>();
  const [hasFailed, setHasFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const reportExpired = useEffectEvent(onSessionExpired);

  useEffect(() => {
    const stop = new AbortController();
    let task: PDFDocumentLoadingTask | undefined;

    async function load() {
      const signal = AbortSignal.any([stop.signal, AbortSignal.timeout(REQUEST_TIMEOUT_MS)]);
      const [{ data, response }, pdfjs] = await Promise.all([
        apiClient(apiUrl, readToken()).GET("/v1/cases/{caseId}/documents/{kind}", {
          params: { path: { caseId, kind } },
          parseAs: "arrayBuffer",
          signal,
        }),
        loadLibrary(),
      ]);
      if (stop.signal.aborted) return;
      if (response.status === 401) return reportExpired();
      if (!data) throw new Error("The API did not return the document");
      task = pdfjs.getDocument({ data });
      const pdf = await task.promise;
      const pages = await Promise.all(
        Array.from({ length: pdf.numPages }, (_, index) => pdf.getPage(index + 1)),
      );
      if (!stop.signal.aborted) setLoaded({ pages, TextLayer: pdfjs.TextLayer });
    }

    // Every cause (no answer, an error answer, a damaged file) has the same way out.
    load().catch(() => {
      if (!stop.signal.aborted) setHasFailed(true);
    });
    return () => {
      stop.abort();
      void task?.destroy();
    };
  }, [apiUrl, caseId, kind, attempt]);

  function tryAgain() {
    area.current?.focus({ preventScroll: true });
    setHasFailed(false);
    setAttempt(attempt + 1);
  }

  const name = DOCUMENT_NAMES[kind];
  return (
    <div
      ref={area}
      tabIndex={-1}
      role="group"
      aria-label={name}
      data-document={kind}
      className="space-y-4"
    >
      {hasFailed && (
        <div role="alert" className="paper space-y-4 p-6">
          <p>The {name.toLowerCase()} could not be loaded.</p>
          <button type="button" className="tool underline" onClick={tryAgain}>
            Try again
          </button>
        </div>
      )}
      {!hasFailed && (loaded
        ? loaded.pages.map((page) => (
            <PdfPage
              key={page.pageNumber}
              page={page}
              TextLayer={loaded.TextLayer}
              kind={kind}
              label={`${name}, page ${page.pageNumber} of ${loaded.pages.length}`}
              {...pageProps}
            />
          ))
        : Array.from({ length: pageCount }, (_, index) => (
            <div key={index} className="paper aspect-[17/22] p-6">
              Loading the {name.toLowerCase()}…
            </div>
          )))}
    </div>
  );
}

/** The library is large, so it loads only when a document is about to be shown. */
async function loadLibrary() {
  const pdfjs = await import("pdfjs-dist");
  pdfjs.GlobalWorkerOptions.workerSrc = new URL(
    "pdfjs-dist/build/pdf.worker.min.mjs",
    import.meta.url,
  ).toString();
  return pdfjs;
}
