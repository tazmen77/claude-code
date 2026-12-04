/** @type {import('next').NextConfig} */
const API = process.env.BOQ_API_URL || "http://127.0.0.1:8000";
export default {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${API}/api/:path*` }];
  },
  experimental: { proxyTimeout: 300_000, middlewareClientMaxBodySize: "200mb" },
};
