"use client";

import { Message } from "@/components/message";
import { focusContent } from "@/lib/focus";

export default function ErrorPage({ retry }: { retry: () => void }) {
  function tryAgain() {
    focusContent();
    retry();
  }

  return (
    <Message title="The service did not answer">
      <p role="alert">
        The service may still be starting, which takes about a minute. Wait a
        moment, then try again.
      </p>
      <button type="button" className="button" onClick={tryAgain}>
        Try again
      </button>
    </Message>
  );
}
