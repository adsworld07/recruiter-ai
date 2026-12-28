import type { NextConfig } from "next";

const API_INTERNAL_URL =
  process.env.API_INTERNAL_URL || process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  allowedDevOrigins: ["localhost", "127.0.0.1"],
  // Development only: keep the Next.js badge off the sidebar's account button.
  devIndicators: { position: "bottom-right" },
  experimental: {
    // Requests to /api/* are proxied to the API, and the proxy buffers at most
    // this much of a body. The default (10 MB) silently cut off a 10 MB resume
    // plus its form fields, and the API then failed on a truncated upload. One
    // maximum-size resume (10 MB, the API's own limit) plus fields fits here;
    // bulk uploads are split into batches below this by the client.
    proxyClientMaxBodySize: "12mb",
  },
  async headers() {
    return [
      {
        // Emails load the logo and the two fonts from here. A font is only used from
        // another origin (a webmail page) if we say it may be.
        source: "/email/:path*",
        headers: [
          { key: "Access-Control-Allow-Origin", value: "*" },
          { key: "Cache-Control", value: "public, max-age=604800" },
        ],
      },
    ];
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${API_INTERNAL_URL}/:path*`,
      },
      {
        // D31: job feeds are handed to LinkedIn, Indeed and aggregators as
        // {APP_URL}/v1/public/job-feeds/... In production the load balancer sends
        // /v1/* to the API first; this makes the same URL work wherever the web
        // app is the only thing on the domain (local, preview, single-host).
        source: "/v1/public/job-feeds/:path*",
        destination: `${API_INTERNAL_URL}/v1/public/job-feeds/:path*`,
      },
    ];
  },
};

export default nextConfig;
