/** Proxy /api to FastAPI so the browser needs no CORS setup. */
const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

export default {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};
