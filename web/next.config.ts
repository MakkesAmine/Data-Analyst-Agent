import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The Docker image serves the standalone output (set by web/Dockerfile). It is left out on
  // Windows, where building it needs symbolic links.
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  cacheComponents: true,
  partialPrefetching: true,
};

export default nextConfig;
