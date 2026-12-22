import type { NextConfig } from "next";

// Cache Components are off on purpose: the content security policy uses a new
// nonce for every request, and prerendered HTML cannot carry one (src/proxy.ts).
const nextConfig: NextConfig = {
  // A worker follows the policy of its own file, not the page's. The PDF worker
  // reads untrusted documents and has no reason to connect to anything.
  headers: async () => [
    {
      source: "/_next/static/:path*",
      headers: [
        { key: "Content-Security-Policy", value: "default-src 'none'" },
        { key: "X-Content-Type-Options", value: "nosniff" },
      ],
    },
  ],
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
