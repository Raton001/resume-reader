import type { NextConfig } from "next";

// Internal URL of the FastAPI backend. Browser requests to /api/* are proxied there, so the app and
// API share one origin (httpOnly cookies, no CORS). Read at build time for rewrites.
const BACKEND = process.env.BACKEND_INTERNAL_URL || "http://localhost:8000";

const securityHeaders = [
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
  {
    key: "Content-Security-Policy",
    value: [
      "default-src 'self'",
      "script-src 'self' 'unsafe-inline'" + (process.env.NODE_ENV === "development" ? " 'unsafe-eval'" : ""),
      "style-src 'self' 'unsafe-inline'",
      "img-src 'self' data: blob:",
      "font-src 'self' data:",
      "connect-src 'self'",
      "frame-ancestors 'none'",
      "base-uri 'self'",
      "form-action 'self'",
      "object-src 'none'",
    ].join("; "),
  },
];

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  cacheComponents: true,
  partialPrefetching: true,
  experimental: {
    // Large archive uploads are streamed through the rewrite proxy; allow slow connections.
    proxyTimeout: 10 * 60 * 1000,
    // Next.js buffers every request body (not only proxy.ts matches) and silently truncates it at this
    // limit, 10 MB by default. A truncated upload keeps its original Content-Length, so the backend
    // waits for bytes that never arrive. Must cover the largest upload request: one 200 MB archive
    // (MAX_UPLOAD_FILE_SIZE_MB) plus multipart overhead.
    proxyClientMaxBodySize: "210mb",
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${BACKEND}/api/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
