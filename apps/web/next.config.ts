import type {NextConfig} from 'next';
import createNextIntlPlugin from 'next-intl/plugin';
const withNextIntl = createNextIntlPlugin('./src/i18n/request.ts');
const api = process.env.API_ORIGIN || 'http://127.0.0.1:8000';
const config: NextConfig = {
  poweredByHeader: false,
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
