// Static export: FastAPI serves the built pages from frontend/out next to the API.
// In development, `next dev` proxies the API to uvicorn on :8765.
const api = process.env.CLAUSEGRAPH_API ?? 'http://127.0.0.1:8765';
const dev = process.env.NODE_ENV === 'development';

export default {
  output: dev ? undefined : 'export',
  trailingSlash: false,
  images: { unoptimized: true },
  ...(dev && {
    async rewrites() {
      return ['ask', 'clause', 'versions', 'contracts', 'health'].map((p) => ({ source: `/${p}/:path*`, destination: `${api}/${p}/:path*` }));
    },
  }),
};
