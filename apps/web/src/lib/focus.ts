export const CONTENT_ID = "content";
/** Where the home page offers the sample, whatever its state. */
export const SAMPLE_AREA_ID = "sample";

/**
 * Call when a control is about to disappear while it has the focus. Without it
 * the focus falls back to the top of the page.
 */
export function focusContent(id: string = CONTENT_ID) {
  document.getElementById(id)?.focus({ preventScroll: true });
}
