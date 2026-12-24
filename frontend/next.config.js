/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  typescript: { ignoreBuildErrors: true },
  eslint: { ignoreDuringBuilds: true },
  distDir: process.env.VERCEL ? '.next' : (process.env.NEXT_DIST_DIR || '.next-local'),
  
  // Standalone 빌드: Docker(Railway)용. Vercel은 자체 서빙 방식을 사용하므로 제외
  ...(process.env.VERCEL ? {} : { output: 'standalone' }),
  
  // 환경변수
  env: {
    NEXT_PUBLIC_API_URL: process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000',
    NEXT_PUBLIC_GOOGLE_MAPS_API_KEY: (process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY || '').replace(/[\r\n]/g, '').trim(),
  },
  
  // 이미지 최적화 (필요시)
  images: {
    unoptimized: true,  // 정적 export 시 필요
  },

  webpack: (config) => {
    config.resolve.fallback = {
      ...(config.resolve.fallback || {}),
      fs: false,
      stream: false,
    };
    config.resolve.alias = {
      ...(config.resolve.alias || {}),
      canvas: false,
    };
    return config;
  },
  
  // 개발환경 프록시 (CORS 우회용)
  async rewrites() {
    // 프로덕션에서는 프록시 불필요 (직접 API 호출)
    if (process.env.NODE_ENV === 'production') {
      return [];
    }
    return [
      {
        source: '/api/:path*',
        destination: 'http://localhost:8000/:path*',
      },
    ];
  },
  
  // 보안 헤더
  async headers() {
    return [
      {
        // 견적서 페이지는 iframe 허용 (워드프레스 등 외부 삽입용)
        source: '/estimate',
        headers: [
          {
            key: 'Content-Security-Policy',
            value: 'frame-ancestors *',
          },
          {
            key: 'X-Content-Type-Options',
            value: 'nosniff',
          },
          {
            key: 'Referrer-Policy',
            value: 'origin-when-cross-origin',
          },
        ],
      },
      {
        // 입고작업 페이지는 same-origin iframe 허용 (관리 화면 팝업용)
        source: '/inbound/:path*',
        headers: [
          {
            key: 'Content-Security-Policy',
            value: "frame-ancestors 'self'",
          },
          {
            key: 'X-Content-Type-Options',
            value: 'nosniff',
          },
        ],
      },
      {
        // 피킹 PWA 서비스 워커는 /warehouse/picking 범위만 제어한다. 주문 데이터는 캐시하지 않는다.
        source: '/warehouse-picking-sw.js',
        headers: [
          {
            key: 'Service-Worker-Allowed',
            value: '/warehouse/picking',
          },
          {
            key: 'Cache-Control',
            value: 'no-cache',
          },
          {
            key: 'Content-Type',
            value: 'application/javascript; charset=utf-8',
          },
        ],
      },
      {
        // 그 외 페이지는 iframe 차단
        source: '/((?!estimate|inbound).*)',
        headers: [
          {
            key: 'X-Frame-Options',
            value: 'DENY',
          },
          {
            key: 'X-Content-Type-Options',
            value: 'nosniff',
          },
          {
            key: 'Referrer-Policy',
            value: 'origin-when-cross-origin',
          },
        ],
      },
    ];
  },
};

module.exports = nextConfig;
