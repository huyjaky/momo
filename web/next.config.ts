import type { NextConfig } from "next";

// Tailwind v4 is wired through the Turbopack CSS loader (no postcss.config).
// The experimental cacheComponents/partialPrefetching flags are dropped: every
// page here is a client component that fetches the FastAPI backend in the
// browser, so there is no server-side dynamic data for them to govern.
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
