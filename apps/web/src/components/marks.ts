import type { Evidence } from "@/lib/api/client";

/** Something the page explains, with the places in the documents that show it. */
export type MarkedItem = { id: string; name: string; evidence: Evidence[] };

/** One choice. Every click makes a new object, so choosing again scrolls again. */
export type Selection = {
  itemId: string;
  /** Which of the item's evidence boxes to show. */
  evidenceIndex: number;
  /** Where the keyboard focus goes. "stay" only scrolls the document. */
  focus: "stay" | "evidence" | "note";
};
