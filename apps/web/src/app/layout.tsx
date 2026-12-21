import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "medbill-audit",
  description: "Find possible errors in an itemized hospital bill.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full">{children}</body>
    </html>
  );
}
