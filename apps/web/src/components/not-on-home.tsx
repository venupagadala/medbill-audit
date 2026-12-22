"use client";

import { usePathname } from "next/navigation";

/** The home page has a header of its own. */
export function NotOnHome({ children }: { children: React.ReactNode }) {
  return usePathname() === "/" ? null : children;
}
