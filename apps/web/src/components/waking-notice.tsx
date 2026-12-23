import { WAKING } from "@/lib/words";

/**
 * Explains a long wait. The text appears after a few seconds, by CSS alone,
 * in space that is kept for it.
 */
export function WakingNotice() {
  return (
    <p role="status" className="max-w-prose text-muted">
      <span className="appears-late mt-2 block">{WAKING}</span>
    </p>
  );
}
