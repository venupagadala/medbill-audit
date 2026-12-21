import { Suspense } from "react";
import { connection } from "next/server";
import { listSamples } from "@/lib/api/client";

export default function Home() {
  return (
    <main className="mx-auto w-full max-w-3xl px-6 py-16">
      <h1 className="text-3xl font-semibold">Check a medical bill</h1>
      <p className="mt-3">
        Find possible errors in an itemized hospital bill. All samples and
        billing codes are fictional.
      </p>
      <h2 className="mt-10 text-xl font-semibold">Sample bills</h2>
      <Suspense fallback={<p className="mt-4">Loading sample bills…</p>}>
        <SampleList />
      </Suspense>
    </main>
  );
}

async function SampleList() {
  await connection();
  const samples = await listSamples();

  return (
    <ul className="mt-4 space-y-3">
      {samples.map((sample) => (
        <li key={sample.id} className="rounded-lg border p-4">
          <h3 className="font-medium">{sample.title}</h3>
          <p className="mt-1 text-sm">{sample.description}</p>
        </li>
      ))}
    </ul>
  );
}
