import type { Metadata } from "next";
import { connection } from "next/server";
import { Brand } from "@/components/brand";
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
            {/* One row from 72rem. Below that, the notice has a row of its own, after any links. */}
            <div className="bill-header mx-auto flex max-w-[88rem] flex-wrap items-center justify-between gap-x-4 px-5 pt-2.5 pb-3 wide:px-8 min-[72rem]:min-h-16 min-[72rem]:py-0">
              <Brand />
              <p className="order-1 basis-full text-[0.875rem] text-muted min-[72rem]:order-none min-[72rem]:ml-auto min-[72rem]:basis-auto">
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
