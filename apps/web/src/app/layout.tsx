import type { Metadata } from "next";
import Link from "next/link";
import { connection } from "next/server";
import { NotOnHome } from "@/components/not-on-home";
import { CONTENT_ID } from "@/lib/focus";
import "./globals.css";

export const metadata: Metadata = {
  description: "Find possible errors in an itemized hospital bill.",
};

export default async function RootLayout({ children }: LayoutProps<"/">) {
  // Every page is rendered per request, so that its scripts carry the nonce
  // set in src/proxy.ts.
  await connection();

  return (
    <html lang="en" className="antialiased">
      <body>
        <NotOnHome>
          <header className="border-b border-rule">
            <div className="mx-auto flex max-w-[88rem] flex-wrap items-baseline justify-between gap-x-8 gap-y-1 px-5 py-3 wide:px-8">
              <Link href="/" className="font-semibold tracking-tight no-underline">
                medbill-audit
              </Link>
              <p className="text-sm text-muted">
                The sample bills and billing codes here are fictional. This is not
                medical or legal advice.
              </p>
            </div>
          </header>
        </NotOnHome>
        {/* Takes the focus when the control that had it goes away. */}
        <div id={CONTENT_ID} tabIndex={-1}>
          {children}
        </div>
      </body>
    </html>
  );
}
