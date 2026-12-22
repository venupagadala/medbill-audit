/**
 * Explains a long wait. The text appears after a few seconds, by CSS alone:
 * scripts do not run in a part of the page that is still being sent. Its space
 * is kept for it, unless what follows must not move before it appears.
 */
export function WakingNotice({ takesNoSpaceUntilShown = false }) {
  return (
    <p role="status" className="max-w-prose text-muted">
      <span className={`appears-late mt-2 block ${takesNoSpaceUntilShown ? "collapsed" : ""}`}>
        The service sleeps when nobody is using it and may be waking up. That takes
        about a minute. You do not need to do anything.
      </span>
    </p>
  );
}
