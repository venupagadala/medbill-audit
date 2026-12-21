"use client";

export default function ErrorPage() {
  return (
    <main className="mx-auto w-full max-w-3xl px-6 py-16">
      <h1 className="text-3xl font-semibold">Something went wrong</h1>
      <p className="mt-3" role="alert">
        The service may still be starting. Wait a minute, then reload the page.
      </p>
    </main>
  );
}
