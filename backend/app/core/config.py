"""
애플리케이션 전역 환경 설정 모듈.

pydantic-settings의 `BaseSettings`를 사용하므로 설정값 우선순위는 다음과 같다:
1. OS 환경변수 (예: Docker Compose의 `environment` 또는 `.env` 주입값)
2. 작업 디렉토리의 `.env` 파일
3. 아래 `Settings` 클래스에 정의된 기본값
"""

from pydantic_settings import BaseSettings
from typing import Optional


class Settings(BaseSettings):
    """백엔드 API 서버와 Celery 워커가 공통으로 참조하는 설정 스키마."""

    # --- 애플리케이션 기본 및 업로드 제한 설정 ---
    APP_NAME: str = "Image Compression Service"
    DEBUG: bool = True
    # 허용 가능한 최대 업로드 파일 크기 (기본 25MB). 메모리/디스크 남용 방지를 위해 스트리밍 중 즉시 검사한다.
    MAX_FILE_SIZE: int = 25 * 1024 * 1024  # 25MB
    # 업로드 시 허용할 MIME 타입 목록 (압축기에서 처리 가능한 포맷만 허용)
    ALLOWED_MIME_TYPES: list[str] = [
        "image/jpeg",
        "image/png",
        "image/webp",
    ]

    # --- Celery 비동기 작업 큐 및 Redis 브로커 설정 ---
    # 기본 호스트명 `redis`는 Docker Compose 내부 네트워크 서비스명을 기준으로 하며,
    # 로컬 직접 실행 시에는 `.env`에서 `redis://localhost:6379/0`으로 오버라이드한다.
    CELERY_BROKER_URL: str = "redis://redis:6379/0"
    CELERY_RESULT_BACKEND: str = "redis://redis:6379/0"

    # --- MinIO(S3 호환 오브젝트 스토리지) 설정 ---
    # `STORAGE_BACKEND="minio"`로 전환했을 때만 사용된다.
    MINIO_ENDPOINT: str = "minio:9000"
    MINIO_ACCESS_KEY: str = "minioadmin"
    MINIO_SECRET_KEY: str = "minioadmin"
    MINIO_BUCKET_NAME: str = "compressed-images"
    MINIO_SECURE: bool = False

    # --- 결과 파일 저장소 선택 ---
    # `"local"`: 컨테이너/호스트 로컬 디스크(`RESULT_DIR`) 사용 (단일 서버/개발 환경 권장)
    # `"minio"`: 다중 워커/분산 환경에서 공유 가능한 MinIO 오브젝트 스토리지 사용
    STORAGE_BACKEND: str = "local"

    # --- 임시 업로드 / 압축 결과 파일 경로 및 수명 설정 ---
    # 업로드된 원본 파일을 스트리밍으로 임시 저장하는 경로 (워커 처리 직후 삭제됨)
    UPLOAD_DIR: str = "/tmp/uploads"
    # 압축 완료된 결과 파일을 보관하는 경로 (Docker 볼륨 마운트 대상)
    RESULT_DIR: str = "/tmp/results"
    # Redis 작업 결과 및 로컬 임시/결과 파일의 자동 만료 보존 시간 (초 단위, 기본 1시간)
    RESULT_TTL_SECONDS: int = 3600
    # 파일 업로드 시 한 번에 읽어 디스크에 기록할 스트리밍 청크 크기 (기본 1MB)
    # 대용량 파일 업로드 시 FastAPI 워커 메모리가 급증하는 것을 방지한다.
    UPLOAD_CHUNK_SIZE: int = 1024 * 1024  # 1MB

    # `.env` 파일을 UTF-8 인코딩으로 읽어 환경변수와 병합
    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


# 모듈 임포트 시점에 설정을 1회 로드하여 전역 싱글턴으로 재사용
settings = Settings()
