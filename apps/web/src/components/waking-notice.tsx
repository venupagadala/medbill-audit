/**
 * Explains a long wait. The text appears after a few seconds, by CSS alone:
 * scripts do not run in a part of the page that is still being sent.
 */
export function WakingNotice() {
  return (
    <p role="status" className="mt-2 max-w-prose text-muted">
      <span className="appears-late">
        The service sleeps when nobody is using it and may be waking up. That takes
        about a minute. You do not need to do anything.
      </span>
    </p>
  );
}
