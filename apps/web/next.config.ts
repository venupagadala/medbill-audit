import type { NextConfig } from "next";

// Cache Components are off on purpose: the content security policy uses a new
// nonce for every request, and prerendered HTML cannot carry one (src/proxy.ts).
const nextConfig: NextConfig = {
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
