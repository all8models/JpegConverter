"""
FastAPI 애플리케이션 진입점 모듈.

- 압축 API 라우터(`/api/*`)와 헬스 체크 엔드포인트(`/health`)를 등록한다.
- 개발 환경에서는 Vite 개발 서버가 프론트엔드를 서빙하지만,
  운영 환경(Dockerfile.prod)에서는 빌드된 React 정적 파일(`/app/static`)을
  FastAPI가 직접 서빙하여 단일 컨테이너로 동작할 수 있도록 구성되어 있다.
"""

import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from app.core.config import settings
from app.api.compress import router as compress_router

# FastAPI 애플리케이션 인스턴스 생성 (Swagger UI / ReDoc 메타데이터 포함)
app = FastAPI(
    title=settings.APP_NAME,
    description="JPEG 압축 원리를 기반으로 이미지를 압축하는 웹서비스 API",
    version="1.0.0",
)

# CORS(Cross-Origin Resource Sharing) 미들웨어 등록
# 개발 환경(Vite :5173 등)과 다양한 클라이언트 도메인에서의 API 호출을 허용한다.
# 실제 운영 환경에 도메인이 고정되면 allow_origins를 해당 도메인 목록으로 제한하는 것이 안전하다.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 프로덕션에서는 특정 도메인으로 제한 필요
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API 라우터를 SPA 정적 파일 fallback 라우트보다 먼저 등록해야
# `/api/...` 요청이 정적 파일 서빙 핸들러에 가로채이지 않고 정상 처리된다.
app.include_router(compress_router)


@app.get("/health")
async def health_check():
    """
    컨테이너 및 로드밸런서 헬스 체크용 엔드포인트.

    Returns:
        서비스 상태(`ok`)와 애플리케이션 이름을 담은 JSON 응답
    """
    return {"status": "ok", "service": settings.APP_NAME}


# ===== 프론트엔드 정적 파일 서빙 (운영 환경 전용) =====
# Dockerfile.prod 빌드 시 React 빌드 결과물(dist)이 `backend/static` 경로에 복사된다.
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "static")

if os.path.exists(STATIC_DIR):
    # Vite가 번들링한 JS/CSS/이미지 에셋 디렉토리(`/assets`)를 정적 마운트한다.
    assets_dir = os.path.join(STATIC_DIR, "assets")
    if os.path.exists(assets_dir):
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    # SPA(Single Page Application) fallback 핸들러:
    # 앞선 API 라우터나 `/health`, `/assets`에 매칭되지 않은 모든 경로는 `index.html`을 반환하여
    # 클라이언트 사이드 라우팅이 동작하도록 한다.
    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        # 존재하지 않는 `/api/...` 엔드포인트 요청은 index.html 대신 명확히 404 JSON을 반환한다.
        if full_path.startswith("api/") or full_path == "api":
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        index_path = os.path.join(STATIC_DIR, "index.html")
        if os.path.exists(index_path):
            return FileResponse(index_path, media_type="text/html")
        return JSONResponse({"detail": "Not Found"}, status_code=404)
