"use client";

import type { PDFPageProxy, TextLayer } from "pdfjs-dist";
import { useEffect, useRef, type RefObject } from "react";
import type { DocumentKind, Evidence } from "@/lib/api/client";
import { isSameArea } from "@/lib/words";
import { scrollBehavior } from "./documents";
import type { MarkedItem, Selection } from "./marks";

// Phones refuse to draw a canvas much larger than this.
const MAX_CANVAS_PIXELS = 16_000_000;
const NUMBER_SPACE_PX = 32;

/** Passed in because the library loads only in the browser, on demand. */
type TextLayerClass = typeof TextLayer;

type PageMark = {
  item: MarkedItem;
  itemNumber: number;
  evidence: Evidence;
  evidenceIndex: number;
};

export function PdfPage({
  page,
  TextLayer,
  kind,
  label,
  desk,
  items,
  selection,
  onSelect,
}: {
  page: PDFPageProxy;
  TextLayer: TextLayerClass;
  kind: DocumentKind;
  label: string;
  desk: RefObject<HTMLDivElement | null>;
  items: MarkedItem[];
  selection: Selection | undefined;
  onSelect: (selection: Selection) => void;
}) {
  const sheet = useRef<HTMLDivElement>(null);
  const picture = useRef<HTMLDivElement>(null);
  const text = useRef<HTMLDivElement>(null);
  const { width, height } = page.getViewport({ scale: 1 });

  useEffect(() => {
    if (!sheet.current || !picture.current || !text.current) return;
    return drawPage(page, TextLayer, sheet.current, picture.current, text.current);
  }, [page, TextLayer]);

  const marks = marksOnPage(items, kind, page.pageNumber);
  return (
    <div
      ref={sheet}
      role="group"
      aria-label={label}
      className="paper sheet"
      style={{ aspectRatio: `${width} / ${height}` }}
    >
      <div ref={picture} aria-hidden="true" className="h-full" />
      <div ref={text} className="text-layer" />
      {marks.map((mark, index) => {
        const { x0, y0, x1, y1 } = mark.evidence.box;
        const isSelected = selection?.itemId === mark.item.id;
        // Marks on the same line would hide each other's number.
        const sharing = marks
          .slice(0, index)
          .filter((other) => isSameArea(other.evidence, mark.evidence)).length;
        return (
          <Mark
            key={`${mark.item.id} ${mark.evidenceIndex}`}
            name={`Note ${mark.itemNumber}. ${mark.item.name}`}
            number={mark.itemNumber}
            isSelected={isSelected}
            selection={
              isSelected && selection.evidenceIndex === mark.evidenceIndex ? selection : undefined
            }
            desk={desk}
            // Percentages of the page keep the box in place at every size.
            style={{
              left: `${(x0 / width) * 100}%`,
              top: `${(y0 / height) * 100}%`,
              width: `${((x1 - x0) / width) * 100}%`,
              height: `${((y1 - y0) / height) * 100}%`,
            }}
            sharing={sharing}
            onClick={() =>
              onSelect({
                itemId: mark.item.id,
                evidenceIndex: mark.evidenceIndex,
                focus: "note",
              })
            }
          />
        );
      })}
    </div>
  );
}

function marksOnPage(items: MarkedItem[], kind: DocumentKind, page: number): PageMark[] {
  return items.flatMap((item, index) =>
    item.evidence
      .map((evidence, evidenceIndex) => ({ item, itemNumber: index + 1, evidence, evidenceIndex }))
      .filter(({ evidence }) => evidence.document === kind && evidence.page === page),
  );
}

function Mark({
  name,
  number,
  isSelected,
  selection,
  desk,
  style,
  sharing,
  onClick,
}: {
  name: string;
  number: number;
  isSelected: boolean;
  /** Set only on the mark that was asked for. */
  selection: Selection | undefined;
  desk: RefObject<HTMLDivElement | null>;
  style: React.CSSProperties;
  /** How many earlier marks cover the same place. */
  sharing: number;
  onClick: () => void;
}) {
  const button = useRef<HTMLButtonElement>(null);

  // Also runs when the mark first appears, so a choice made while the document
  // was still loading is shown once it is there.
  useEffect(() => {
    if (!selection || selection.focus === "note" || !button.current || !desk.current) return;
    showInMiddle(desk.current, button.current);
    if (selection.focus === "evidence") button.current.focus({ preventScroll: true });
  }, [selection, desk]);

  return (
    <button
      ref={button}
      type="button"
      className="mark"
      aria-current={isSelected || undefined}
      style={style}
      onClick={onClick}
    >
      <span
        className="badge mark-number"
        style={sharing === 0 ? undefined : { left: `calc(100% + ${(sharing - 1) * 1.6}em)` }}
        aria-hidden="true"
      >
        {number}
      </span>
      <span className="sr-only">{name}. Go to the note.</span>
    </button>
  );
}

/** Scrolls the documents to the mark, and the window too if that is not enough. */
function showInMiddle(desk: HTMLElement, mark: HTMLElement) {
  const view = desk.getBoundingClientRect();
  const box = mark.getBoundingClientRect();
  const isWider = box.width + NUMBER_SPACE_PX > view.width;
  const scrollTop = desk.scrollTop + box.top + box.height / 2 - (view.top + view.height / 2);
  const farthest = desk.scrollHeight - desk.clientHeight;
  const top = Math.min(Math.max(scrollTop, 0), farthest) - desk.scrollTop;
  desk.scrollBy({
    top,
    // A line wider than the view is shown from its start, with its number.
    left: isWider
      ? box.left - NUMBER_SPACE_PX - view.left
      : box.left + box.width / 2 - (view.left + view.width / 2),
    behavior: scrollBehavior(),
  });
  // In a short window the documents do not stay in view. When the page has just
  // been moved, the browser drops a smooth scroll that starts before the next frame.
  // A jump would not do: what is left of a scroll in progress is added to it.
  if (box.top - top < 0 || box.bottom - top > innerHeight) {
    const show = () => desk.scrollIntoView({ block: "nearest", behavior: scrollBehavior() });
    requestAnimationFrame(() => requestAnimationFrame(show));
  }
}

/** Draws the page and draws it again when its size changes. Returns a stop function. */
function drawPage(
  page: PDFPageProxy,
  TextLayer: TextLayerClass,
  sheet: HTMLElement,
  picture: HTMLElement,
  text: HTMLElement,
): () => void {
  const pageSize = page.getViewport({ scale: 1 });
  let drawing: ReturnType<PDFPageProxy["render"]> | undefined;

  // Real text over the picture, to select, search and read aloud.
  const textLayer = new TextLayer({
    textContentSource: page.streamTextContent(),
    container: text,
    viewport: pageSize,
  });
  textLayer.render().catch(ignoreCancelled);

  function draw() {
    const scale = sheet.clientWidth / pageSize.width;
    text.style.setProperty("--total-scale-factor", String(scale));

    const sharpness = Math.min(
      scale * devicePixelRatio,
      Math.sqrt(MAX_CANVAS_PIXELS / (pageSize.width * pageSize.height)),
    );
    const viewport = page.getViewport({ scale: sharpness });
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(viewport.width);
    canvas.height = Math.floor(viewport.height);
    drawing?.cancel();
    drawing = page.render({ canvas, viewport });
    // The old picture stays until the new one is ready.
    drawing.promise.then(() => picture.replaceChildren(canvas), ignoreCancelled);
  }

  const observer = new ResizeObserver(draw);
  observer.observe(sheet);
  return () => {
    observer.disconnect();
    drawing?.cancel();
    textLayer.cancel();
    text.replaceChildren();
  };
}

function ignoreCancelled(error: unknown) {
  const isExpected =
    error instanceof Error &&
    ["RenderingCancelledException", "AbortException"].includes(error.name);
  if (!isExpected) throw error;
}
