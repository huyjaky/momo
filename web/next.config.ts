import type { NextConfig } from "next";

// Tailwind v4 is wired through the Turbopack CSS loader (no postcss.config).
// The experimental cacheComponents/partialPrefetching flags are dropped: every
// page here is a client component that fetches the FastAPI backend in the
// browser, so there is no server-side dynamic data for them to govern.
// The console calls the FastAPI backend same-origin at /api/* and this rewrite proxies
// it to the engine (default 127.0.0.1:8050, override with MINIRED_API_PROXY). Serving the
// UI and the API behind one origin means no CORS in dev or `next start`, and the browser
// never needs a cross-origin grant. Point the client straight at the backend instead by
// setting NEXT_PUBLIC_API_BASE (see lib/api.ts).
const API_PROXY = (process.env.MINIRED_API_PROXY ?? "http://127.0.0.1:8050").replace(/\/+$/, "");

const nextConfig: NextConfig = {
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API_PROXY}/api/:path*` }];
  },
};

export default nextConfig;
