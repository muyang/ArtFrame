import type {NextConfig} from 'next';
import createNextIntlPlugin from 'next-intl/plugin';
const withNextIntl = createNextIntlPlugin('./src/i18n/request.ts');
const api = process.env.API_ORIGIN || 'http://127.0.0.1:8000';
const config: NextConfig = {
  poweredByHeader: false,
  // Docker images use the self-contained server (deploy/web.Dockerfile sets NEXT_OUTPUT=standalone).
  ...(process.env.NEXT_OUTPUT === 'standalone' ? {output: 'standalone' as const} : {}),
  async rewrites() {
    return [
      {source: '/api/:path*', destination: `${api}/api/:path*`},
      {source: '/media/:path*', destination: `${api}/media/:path*`},
      {source: '/uploads/:path*', destination: `${api}/uploads/:path*`},
      {source: '/tiles/:path*', destination: `${api}/tiles/:path*`}
    ];
  }
};
export default withNextIntl(config);
