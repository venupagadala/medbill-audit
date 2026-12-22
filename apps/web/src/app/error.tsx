"use client";

import { Message } from "@/components/message";

export default function ErrorPage({ retry }: { retry: () => void }) {
  return (
    <Message title="The service did not answer">
      <p role="alert">
        The service may still be starting, which takes about a minute. Wait a
        moment, then try again.
      </p>
      <button type="button" className="button" onClick={retry}>
        Try again
      </button>
    </Message>
  );
}
