import type { Evidence } from "@/lib/api/client";

/** Something the page explains, with the places in the documents that show it. */
export type MarkedItem = { id: string; name: string; evidence: Evidence[] };

/** Several unclear fields can share a path, so their place in the list names them. */
export function unclearItemId(index: number): string {
  return `unclear-${index + 1}`;
}

/** One choice. Every click makes a new object, so choosing again scrolls again. */
export type Selection = {
  itemId: string;
  /** Which of the item's evidence boxes to show. */
  evidenceIndex: number;
  /** Where the keyboard focus goes. "stay" only scrolls the document. */
  focus: "stay" | "evidence" | "note";
};
