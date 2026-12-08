import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * Vite 개발 서버 및 빌드 설정.
 *
 * - Docker 통합 컨테이너 내부 및 호스트 로컬 개발 환경 모두에서 동일하게 동작하도록
 *   환경변수(`VITE_BACKEND_HOST`)로 백엔드 프록시 대상을 전환할 수 있다.
 * - 브라우저에서 `/api/*`로 보낸 요청은 Vite 개발 서버가 백엔드(`:8000`)로 프록시하므로
 *   개발 중 CORS 문제 없이 동일 오리진(`/api`)처럼 API를 호출할 수 있다.
 */
const BACKEND_HOST = process.env.VITE_BACKEND_HOST || 'localhost';

export default defineConfig({
  plugins: [react()],
  server: {
    // 컨테이너 외부(호스트 브라우저)에서도 접속할 수 있도록 모든 네트워크 인터페이스 바인딩
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': {
        target: `http://${BACKEND_HOST}:8000`,
        changeOrigin: true,
      },
    },
  },
});
