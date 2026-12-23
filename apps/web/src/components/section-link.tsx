"use client";

import Link from "next/link";
import { focusContent } from "@/lib/focus";

/**
 * Leads to a section of the page. A plain "#" link would add a history entry
 * that the router ignores on Back, and the router's link does not move the focus.
 */
export function SectionLink({
  id,
  className,
  onChoose,
  children,
}: {
  id: string;
  className?: string;
  onChoose?: () => void;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={`#${id}`}
      className={className}
      onNavigate={() => {
        onChoose?.();
        focusContent(id);
        // The router does not scroll when the address already ends in this "#".
        document.getElementById(id)?.scrollIntoView();
      }}
    >
      {children}
    </Link>
  );
}
