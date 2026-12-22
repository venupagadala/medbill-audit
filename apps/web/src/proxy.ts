import { NextResponse, type NextRequest } from "next/server";
import { apiUrl } from "@/lib/api/client";

const isDevelopment = process.env.NODE_ENV === "development";

export function proxy(request: NextRequest) {
  const policy = contentSecurityPolicy(crypto.randomUUID());

  // Next.js reads the nonce from the request's policy and puts it on its own scripts.
  const headers = new Headers(request.headers);
  headers.set("Content-Security-Policy", policy);

  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  response.headers.set("Referrer-Policy", "no-referrer");
  response.headers.set("X-Content-Type-Options", "nosniff");
  return response;
}

function contentSecurityPolicy(nonce: string): string {
  // The development server needs eval and inline styles. Production allows neither.
  return [
    "default-src 'none'",
    `script-src 'self' 'nonce-${nonce}'${isDevelopment ? " 'unsafe-eval'" : ""}`,
    `style-src 'self'${isDevelopment ? " 'unsafe-inline'" : ""}`,
    "img-src 'self'",
    "font-src 'self'",
    "worker-src 'self'",
    `connect-src 'self' ${new URL(apiUrl()).origin}`,
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'none'",
  ].join("; ");
}

export const config = {
  // Real static files only. Any other address answers with a page of ours.
  matcher: "/((?!_next/static/|favicon\\.ico$).*)",
};
