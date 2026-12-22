"use client";

import { useEffect, useState } from "react";

const PATIENCE_MS = 5_000;

/** Explains a long wait. Says nothing while the wait is still normal. */
export function WakingNotice() {
  const [isLong, setIsLong] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setIsLong(true), PATIENCE_MS);
    return () => clearTimeout(timer);
  }, []);

  return (
    <p role="status" className="mt-2 max-w-prose text-muted">
      {isLong &&
        "The service sleeps when nobody is using it and may be waking up. That takes about a minute. You do not need to do anything."}
    </p>
  );
}
