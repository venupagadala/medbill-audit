export const CONTENT_ID = "content";

/**
 * Call when a control is about to disappear while it has the focus. Without it
 * the focus falls back to the top of the page.
 */
export function focusContent() {
  document.getElementById(CONTENT_ID)?.focus({ preventScroll: true });
}
