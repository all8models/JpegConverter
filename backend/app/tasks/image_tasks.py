"""
Celery 비동기 이미지 압축 태스크 및 스토리지/임시 파일 수명 관리 모듈.

설계 포인트:
- API 서버에서 받은 최대 25MB 이미지 바이너리를 Redis 브로커에 직접 직렬화해 넣으면
  JSON 직렬화 오버헤드(~33MB)로 Redis 메모리가 급증하므로, 디스크(`UPLOAD_DIR`)의
  임시 파일 경로(`input_path`)만 메시지로 전달한다.
- 워커는 처리 성공/실패 여부와 관계없이 `finally` 블록에서 임시 업로드 파일을 즉시 삭제한다.
- 로컬 스토리지 사용 시 만료 시간(`RESULT_TTL_SECONDS`)이 지난 오래된 결과물도 주기적으로 정리한다.
"""

from functools import lru_cache
import io
import logging
import os
import shutil
import time
from typing import TYPE_CHECKING, Optional
from celery import Celery
from app.core.config import settings
from app.services.compressor import OutputFormat, compress_image_with_info

# MinIO는 STORAGE_BACKEND="minio"일 때만 필요하므로 타입 검사 시에만 임포트한다.
if TYPE_CHECKING:
    from minio import Minio

logger = logging.getLogger(__name__)

# FastAPI와 Celery 워커가 공유하는 Celery 애플리케이션 인스턴스
celery_app = Celery(
    "image_compression",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
)

celery_app.conf.update(
    # 보안 및 호환성을 위해 pickle 대신 JSON 직렬화를 사용
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="Asia/Seoul",
    enable_utc=True,
    # 워커가 태스크 실행을 시작했음을 상태(`STARTED`)로 추적
    task_track_started=True,
    # 작업 완료 후에만 브로커 ACK를 보내 워커 비정상 종료 시 작업 유실 방지
    task_acks_late=True,
    # 무거운 이미지 처리 작업이 한 워커에 몰리지 않도록 1개씩만 선점(prefetch)
    worker_prefetch_multiplier=1,
    # Celery 6.0 대비 시작 시 브로커 재연결 재시도 활성화
    broker_connection_retry_on_startup=True,
    # Redis 결과 백엔드에 저장되는 작업 메타데이터가 영구 누적되지 않도록 TTL 설정
    result_expires=settings.RESULT_TTL_SECONDS,
    # 비정상적으로 오래 걸리는 손상 이미지 디코딩을 막기 위한 실행 시간 제한 (초)
    task_time_limit=120,
    task_soft_time_limit=100,
)


@lru_cache(maxsize=1)
def get_minio_client() -> "Minio":
    """
    MinIO 클라이언트를 프로세스당 1회만 생성해 커넥션 풀을 재사용한다.

    로컬 스토리지 모드에서는 호출되지 않으며 지연 임포트로 초기 메모리 사용량을 줄인다.
    """
    from minio import Minio

    return Minio(
        settings.MINIO_ENDPOINT,
        access_key=settings.MINIO_ACCESS_KEY,
        secret_key=settings.MINIO_SECRET_KEY,
        secure=settings.MINIO_SECURE,
    )


def save_to_local(task_id: str, compressed_bytes: bytes, output_format: OutputFormat) -> tuple[str, str]:
    """
    압축 완료된 이미지 바이트를 로컬 결과 디렉토리(`/tmp/results/{task_id}/`)에 저장한다.

    Args:
        task_id: Celery 작업 고유 ID
        compressed_bytes: 압축 완료된 이미지 바이트
        output_format: 출력 포맷 (`"jpeg"` -> `.jpg`, `"png"` -> `.png`)

    Returns:
        `(저장된 전체 파일 경로, 파일명)` 튜플
    """
    task_dir = os.path.join(settings.RESULT_DIR, task_id)
    os.makedirs(task_dir, exist_ok=True)

    file_ext = "jpg" if output_format == "jpeg" else "png"
    filename = f"compressed.{file_ext}"
    filepath = os.path.join(task_dir, filename)

    with open(filepath, "wb") as f:
        f.write(compressed_bytes)

    return filepath, filename


def cleanup_expired_files(directory: str, ttl_seconds: int) -> None:
    """
    지정된 디렉토리에서 보존 기간(`ttl_seconds`)이 지난 오래된 파일 및 하위 폴더를 삭제한다.

    별도 cron 데몬 없이도 로컬 디스크(`/tmp/results`, `/tmp/uploads`)가 가득 차는 것을 방지한다.
    개별 항목 삭제 실패 시 전체 작업을 중단하지 않고 경고 로그만 남긴다.
    """
    if not os.path.isdir(directory):
        return

    cutoff = time.time() - ttl_seconds
    try:
        entries = list(os.scandir(directory))
    except OSError as exc:
        logger.warning("임시 디렉토리 스캔 실패 (%s): %s", directory, exc)
        return

    for entry in entries:
        try:
            # 심볼릭 링크를 따라가지 않고 엔트리 자체의 수정 시각만 비교
            if entry.stat(follow_symlinks=False).st_mtime >= cutoff:
                continue
            if entry.is_dir(follow_symlinks=False):
                shutil.rmtree(entry.path)
            else:
                os.unlink(entry.path)
        except OSError as exc:
            logger.warning("만료 파일 삭제 실패 (%s): %s", entry.path, exc)


@celery_app.task(bind=True, name="compress_image_task")
def compress_image_task(
    self,
    input_path: str,
    quality: int = 75,
    max_width: Optional[int] = None,
    max_height: Optional[int] = None,
    strip_metadata: bool = True,
    output_format: OutputFormat = "jpeg",
) -> dict[str, object]:
    """
    Celery 워커에서 실행되는 메인 이미지 압축 비동기 태스크.

    진행 단계별로 Celery custom state(`PROCESSING`)를 업데이트하여
    프론트엔드 폴링 API(`/api/status/{task_id}`)가 실시간 진행률을 표시할 수 있게 한다.
    """
    task_id = self.request.id
    file_ext = "jpg" if output_format == "jpeg" else "png"

    try:
        # 1단계 (20%): 임시 업로드 파일 읽기 시작
        self.update_state(state="PROCESSING", meta={"progress": 20})

        with open(input_path, "rb") as f:
            image_bytes = f.read()

        # 너비/높이 중 하나만 지정된 경우 나머지 축은 사실상 무제한(99999)으로 두어 비율 유지 리사이즈
        max_size = (
            (max_width or 99999, max_height or 99999)
            if (max_width or max_height)
            else None
        )

        # 2단계: 단일 디코딩으로 원본 정보 추출 및 포맷별 압축 수행
        compressed = compress_image_with_info(
            input_stream=image_bytes,
            quality=quality,
            max_size=max_size,
            strip_metadata=strip_metadata,
            output_format=output_format,
        )
        compressed_bytes = compressed.compressed_bytes

        # 3단계 (70%): 압축 완료, 스토리지 저장 시작
        self.update_state(state="PROCESSING", meta={"progress": 70})

        if settings.STORAGE_BACKEND == "minio":
            # MinIO 버킷 존재 여부를 확인하고 없으면 생성한 뒤 오브젝트 업로드
            minio_client = get_minio_client()
            bucket_name = settings.MINIO_BUCKET_NAME
            if not minio_client.bucket_exists(bucket_name):
                minio_client.make_bucket(bucket_name)
            object_name = f"{task_id}/compressed.{file_ext}"
            minio_client.put_object(
                bucket_name=bucket_name,
                object_name=object_name,
                data=io.BytesIO(compressed_bytes),
                length=len(compressed_bytes),
                content_type=f"image/{output_format}",
            )
        else:
            # 로컬 디스크 저장 후 만료된 이전 결과물 및 잔여 업로드 파일 정리
            save_to_local(task_id, compressed_bytes, output_format)
            cleanup_expired_files(settings.RESULT_DIR, settings.RESULT_TTL_SECONDS)
            cleanup_expired_files(settings.UPLOAD_DIR, settings.RESULT_TTL_SECONDS)

        # 4단계 (90%): 저장 완료, 최종 통계 메타데이터 반환 준비
        self.update_state(state="PROCESSING", meta={"progress": 90})

        original_size = len(image_bytes)
        compressed_size = len(compressed_bytes)
        # 압축 배율 계산 (예: 1000 -> 250이면 4.0배)
        ratio = round(original_size / compressed_size, 1) if compressed_size > 0 else 0.0

        # Celery가 반환값(dict)을 자동으로 SUCCESS 상태의 `result`로 Redis에 저장한다.
        return {
            "task_id": task_id,
            "original_size": original_size,
            "compressed_size": compressed_size,
            "ratio": ratio,
            "original_info": compressed.original_info,
            "filename": f"compressed.{file_ext}",
        }
    except Exception:
        # 스택 트레이스를 로그에 남기고 예외를 그대로 전파하여 Celery가 FAILURE 상태로 기록하게 한다.
        logger.exception("이미지 압축 태스크 실패 (task_id=%s)", task_id)
        raise
    finally:
        # 작업이 성공하든 실패하든 원본 임시 업로드 파일은 반드시 디스크에서 즉시 삭제한다.
        if input_path and os.path.exists(input_path):
            try:
                os.unlink(input_path)
            except OSError as exc:
                logger.warning("임시 업로드 파일 삭제 실패 (%s): %s", input_path, exc)
