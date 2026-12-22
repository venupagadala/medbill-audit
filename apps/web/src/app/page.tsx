import { Suspense } from "react";
import { ExampleBill } from "@/components/example-bill";
import { SampleLink, Samples } from "@/components/samples";
import { WakingNotice } from "@/components/waking-notice";
import { apiUrl, listSamples } from "@/lib/api/client";
import { SAMPLE_AREA_ID } from "@/lib/focus";
import { LOADING_SAMPLE } from "@/lib/words";

const STEPS = [
  {
    term: "You see the papers",
    text: "The bill and its insurance statement open in this browser tab. You do not need an account.",
  },
  {
    term: "The app checks them",
    text: "It reads the charges and totals, then looks for the four kinds of errors above. The page shows how far it is.",
  },
  {
    term: "You get notes",
    text: "Each possible error has a number on the bill and a note that explains it. You also see which checks could not run, and why. What you ask the billing office is up to you: the app contacts no one.",
  },
];

const LIMITS = [
  {
    term: "These are possible errors, not proof",
    text: "A marked charge can be right, and a bill without marks can still be wrong. This is not medical or legal advice.",
  },
  {
    term: "You cannot upload your own bill",
    text: "There are only sample bills here. The bills, the hospital and the billing codes are fictional.",
  },
  {
    term: "What you open is deleted after 7 days",
    text: "Until then, a closed tab may be reopened in this browser, so take care on a shared computer.",
  },
];

export default function Home() {
  return (
    <main>
      <title>medbill-audit: see what to question on a hospital bill</title>
      <div className="mx-auto grid max-w-[88rem] items-start gap-4 px-5 pt-8 pb-9 wide:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)] wide:gap-x-10 wide:px-8 wide:pt-12">
        <h1 className="page-title">See what to question on a hospital bill</h1>
        <div>
          <p className="max-w-[38rem] text-[1.125rem] text-pretty">
            For patients and the people helping them. medbill-audit goes through
            an itemized bill, marks the lines that may be wrong and explains why
            in plain words, so you know what to ask the billing office.
          </p>
          <div id={SAMPLE_AREA_ID} tabIndex={-1} className="mt-5 min-h-11">
            <Suspense
              fallback={
                <>
                  <p role="status" className="flex min-h-11 items-center">
                    {LOADING_SAMPLE}
                  </p>
                  <WakingNotice takesNoSpaceUntilShown />
                </>
              }
            >
              <SampleList />
            </Suspense>
          </div>
        </div>
      </div>

      <ExampleBill />

      <div className="mx-auto grid max-w-[88rem] gap-11 px-5 pt-11 pb-16 wide:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)] wide:gap-x-10 wide:px-8 wide:pt-14 wide:pb-20">
        <section aria-labelledby="next">
          <h2 id="next" className="section-title">
            What happens when you open the sample
          </h2>
          <Facts facts={STEPS} itemClass="sm:grid" textClass="sm:mt-0" />
          <SampleLink className="mt-4 inline-flex min-h-11 items-center font-semibold text-action" />
        </section>
        <section aria-labelledby="limits">
          <h2 id="limits" className="section-title">
            Good to know first
          </h2>
          <Facts facts={LIMITS} itemClass="sm:grid wide:block" textClass="sm:max-wide:mt-0" />
        </section>
      </div>
    </main>
  );
}

function Facts({
  facts,
  itemClass,
  textClass,
}: {
  facts: typeof STEPS;
  itemClass: string;
  textClass: string;
}) {
  return (
    <dl className="mt-4 divide-y divide-rule border-y border-rule">
      {facts.map(({ term, text }) => (
        <div key={term} className={`grid-cols-[11rem_1fr] gap-x-6 py-[0.9rem] ${itemClass}`}>
          <dt className="font-semibold">{term}</dt>
          <dd className={`mt-[0.15rem] max-w-[38rem] ${textClass}`}>{text}</dd>
        </div>
      ))}
    </dl>
  );
}

async function SampleList() {
  // A list that did not arrive is shown in place, so the rest of the page stays.
  const samples = await listSamples().catch((error: Error) => {
    // The type or the status only: nothing about a visitor or an address.
    const reason = typeof error.cause === "number" ? `status ${error.cause}` : error.name;
    console.error(`The sample list could not be loaded: ${reason}`);
    return undefined;
  });
  return <Samples apiUrl={apiUrl()} samples={samples} />;
}
