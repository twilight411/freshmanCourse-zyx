import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  typescript: {
    ignoreBuildErrors: true,
  },
  output: process.env.RSI_SPRING_URL ? undefined : 'export',
  ...(process.env.RSI_BIRD_PILOT === "1" ? { distDir: ".next/bird-pilot" } : {}),
  ...(process.env.RSI_SPRING_URL ? { devIndicators: false as const } : {}),
  images: {
    unoptimized: true,
    localPatterns: [
      {
        pathname: "/horsecoder-storage/**",
      },
    ],
  },
  async rewrites() {
    if (process.env.NODE_ENV !== "development") {
      return [];
    }

    return [
      ...(process.env.RSI_SPRING_URL ? [{
        source: "/rsi-spring/api-docs",
        destination: new URL("/v2/api-docs", process.env.RSI_SPRING_URL).href,
      }, {
        source: "/rsi-spring/bird/summary",
        destination: new URL("/api/local/bird/summary", process.env.RSI_SPRING_URL).href,
      }, {
        source: "/rsi-spring/bird-workflow/:path*",
        destination: new URL("/api/local/bird-workflow/:path*", process.env.RSI_SPRING_URL).href,
      }] : []),
      {
        source: "/rsi-bird-status/progress",
        destination: "http://127.0.0.1:8766/progress",
      },
      {
        source: "/rsi-bird-status/cases/:id",
        destination: "http://127.0.0.1:8766/cases/:id",
      },
      {
        source: "/rsi-bird-comparison/cases/:id",
        destination: "http://127.0.0.1:8767/cases/:id",
      },
      {
        source: "/rsi-bird-pair/progress",
        destination: "http://127.0.0.1:8768/progress",
      },
      {
        source: "/rsi-bird-pair/cases/:id",
        destination: "http://127.0.0.1:8768/cases/:id",
      },
      {
        source: "/rsi-case-api/:path*",
        destination: "http://127.0.0.1:8790/:path*",
      },
      {
        source: "/rsi-memory-api/:path*",
        destination: "http://127.0.0.1:8765/:path*",
      },
      {
        source: "/mall-dialogue/:path*",
        destination: "http://127.0.0.1:30432/:path*",
      },
      {
        source: "/app-im/:path*",
        destination: "http://127.0.0.1:41229/:path*",
      },
      {
        source: "/horsecoder-storage/:path*",
        destination: "http://192.168.3.221:10104/:path*",
      },
    ];
  },
};

export default nextConfig;
