import { PHASE_DEVELOPMENT_SERVER } from 'next/constants.js';

/**
 * Address of the FastAPI service. `next dev` expects it on this machine if nothing else is set. BUILTIN_API=1 makes
 * `next dev` answer with the older built-in API instead. That one is no longer developed: it lacks most of what the pages
 * offer today, has no sign-in or sign-up limits and cannot end a session on the server. Building or starting for production without
 * it, or without the secret shared with the API, stops here. Vercel previews are production builds too, so set both for
 * Preview as well.
 */
function backendUrl(phase) {
  const url = (process.env.BACKEND_URL ?? '').trim().replace(/\/+$/, '');
  const development = phase === PHASE_DEVELOPMENT_SERVER && !process.env.VERCEL;
  if (development && process.env.BUILTIN_API === '1') return null;
  if (development && !url) return 'http://127.0.0.1:8000';
  if (!/^https?:\/\/[^/]/.test(url)) {
    throw new Error(
      `BACKEND_URL is ${url ? 'not a web address' : 'not set'}. Set it to the address of the BrainBridge API, for example https://your-api.vercel.app, and build again.`
    );
  }
  const secret = (process.env.PROXY_SECRET ?? '').trim();
  if (!development && secret.length < 32) {
    throw new Error(
      `PROXY_SECRET is ${secret ? 'too short' : 'not set'}. Set the same random value of at least 32 characters as in the API project (for example: openssl rand -hex 32) and build again.`
    );
  }
  return url;
}

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  compress: true,
  serverExternalPackages: ['pg'],
  experimental: {
    // Without these, Next.js cuts what it passes on to the API at 10 MB and gives up after 30 seconds. A 20 MB document
    // travels as 27 MB, and an answer may have to wait for two AI services, one after the other.
    middlewareClientMaxBodySize: '30mb',
    proxyTimeout: 90_000,
    // A page that was opened before is shown again without asking the server. This is only the empty page: no page reads data
    // on the server. What it shows comes from /api, where permission is checked and TanStack Query decides what is fresh.
    staleTimes: { dynamic: 300, static: 300 },
    optimizePackageImports: [
      'lucide-react',
      'recharts',
      'framer-motion',
      'date-fns',
      '@tanstack/react-query',
    ],
  },
};

export default function config(phase) {
  const backend = backendUrl(phase);
  return {
    ...nextConfig,
    // No other site may show these pages inside its own, where it could trick people into clicking.
    async headers() {
      return [{
        source: '/:path*',
        headers: [
          { key: 'X-Frame-Options', value: 'DENY' },
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
        ],
      }];
    },
    // Every /api call is proxied to the API before the built-in routes are considered. Cookies stay first-party.
    async rewrites() {
      return backend ? { beforeFiles: [{ source: '/api/:path*', destination: `${backend}/api/:path*` }] } : {};
    },
  };
}
