import { Suspense } from "react";
import { MarkedBillExample } from "@/components/marked-bill-example";
import { Samples } from "@/components/samples";
import { WakingNotice } from "@/components/waking-notice";
import { apiUrl, listSamples } from "@/lib/api/client";

export default function Home() {
  return (
    <main className="mx-auto max-w-[88rem] px-5 pb-20 wide:px-8">
      <title>medbill-audit: check a hospital bill</title>
      <div className="grid items-center gap-x-16 gap-y-10 py-10 wide:grid-cols-[minmax(0,5fr)_minmax(0,6fr)] wide:py-16">
        <div>
          <h1 className="page-title">Is your hospital bill right?</h1>
          <p className="mt-5 max-w-prose text-lg">
            Hospital bills can contain mistakes, and they are hard to read. This
            tool goes through a bill line by line, marks what looks wrong and
            explains why in plain words, so you know what to ask about.
          </p>
        </div>
        <MarkedBillExample />
      </div>

      <section aria-labelledby="samples" className="grid gap-x-16 gap-y-6 border-t border-rule pt-10 wide:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
        <div>
          <h2 id="samples" className="section-title">
            Try it with a sample bill
          </h2>
          <p className="mt-2 max-w-prose text-muted">
            You cannot upload your own bill here. Everything you open is private to
            this browser tab and deleted after 7 days.
          </p>
        </div>
        <Suspense
          fallback={
            <div>
              <p>Loading sample bills…</p>
              <WakingNotice />
            </div>
          }
        >
          <SampleList />
        </Suspense>
      </section>
    </main>
  );
}

async function SampleList() {
  return <Samples apiUrl={apiUrl()} samples={await listSamples()} />;
}
