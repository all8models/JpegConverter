"""
이미지 압축 요청, 상태 조회, 결과 다운로드 REST API 라우터 모듈.

엔드포인트 목록:
- `POST /api/compress`: 업로드 파일을 청크 스트리밍 저장 후 Celery 비동기 작업 등록
- `GET /api/status/{task_id}`: Celery 작업 상태 및 진행률/완료 통계 조회
- `GET /api/download/{task_id}`: 압축 완료된 이미지 파일 다운로드 (로컬 FileResponse 또는 MinIO)
"""

import logging
import os
import re
import uuid
from typing import Optional

import aiofiles
from celery.result import AsyncResult
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response

from app.core.config import settings
from app.models.schemas import (
    CompletedResponse,
    ErrorResponse,
    StatusResponse,
    TaskResponse,
    TaskStatusResponse,
)
from app.services.compressor import OutputFormat
from app.tasks.image_tasks import compress_image_task, get_minio_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["compression"])

# 경로 탐색(Path Traversal) 공격을 차단하기 위해 UUID/hex 형식의 작업 ID만 허용
_TASK_ID_PATTERN = re.compile(r"^[0-9a-fA-F-]{1,64}$")


def _validate_task_id(task_id: str) -> str:
    """
    URL 경로 파라미터로 전달된 `task_id` 형식을 검증한다.

    `../` 등의 특수 문자가 파일 시스템 경로 조합에 들어가는 것을 사전에 차단한다.
    """
    if not _TASK_ID_PATTERN.match(task_id):
        raise HTTPException(status_code=400, detail="유효하지 않은 작업 ID입니다.")
    return task_id


def _remove_file_quietly(path: str) -> None:
    """업로드 검증 실패나 큐 등록 실패 시 남은 임시 파일을 안전하게 삭제한다."""
    if not os.path.exists(path):
        return
    try:
        os.unlink(path)
    except OSError as exc:
        logger.warning("임시 파일 정리 실패 (%s): %s", path, exc)


@router.post("/compress", response_model=TaskResponse)
async def compress_image_endpoint(
    file: UploadFile = File(...),
    quality: int = Form(default=75, ge=1, le=100),
    max_width: Optional[int] = Form(default=None, ge=1),
    max_height: Optional[int] = Form(default=None, ge=1),
    strip_metadata: bool = Form(default=True),
    output_format: OutputFormat = Form(default="jpeg"),
) -> TaskResponse:
    """
    이미지를 청크 단위로 디스크에 스트리밍 저장한 뒤 비동기 압축 작업을 등록한다.

    - 본문을 읽기 전에 MIME 타입을 먼저 검사해 비허용 파일의 불필요한 전송/저장을 차단한다.
    - `UPLOAD_CHUNK_SIZE`(1MB) 단위로 읽으면서 `MAX_FILE_SIZE`(25MB)를 초과하면
      즉시 읽기를 중단하고 413 응답을 반환해 서버 OOM을 방지한다.
    """
    # 1. 본문 읽기 전 MIME 타입 사전 검증
    if file.content_type not in settings.ALLOWED_MIME_TYPES:
        await file.close()
        raise HTTPException(
            status_code=400,
            detail=f"지원하지 않는 파일 형식입니다. 지원 형식: {', '.join(settings.ALLOWED_MIME_TYPES)}",
        )

    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    # 예측 불가능한 UUID 파일명을 사용해 동시 업로드 간 파일명 충돌을 방지한다.
    upload_path = os.path.join(settings.UPLOAD_DIR, uuid.uuid4().hex)
    total_size = 0
    enqueued = False

    try:
        # 2. 비동기 청크 스트리밍으로 임시 업로드 파일 기록 (메모리 사용량을 1MB 수준으로 유지)
        async with aiofiles.open(upload_path, "wb") as out_file:
            while chunk := await file.read(settings.UPLOAD_CHUNK_SIZE):
                total_size += len(chunk)
                if total_size > settings.MAX_FILE_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail=f"파일 크기가 너무 큽니다. 최대 {settings.MAX_FILE_SIZE // (1024 * 1024)}MB까지 허용됩니다.",
                    )
                await out_file.write(chunk)

        # 0바이트 빈 파일 업로드 방어
        if total_size == 0:
            raise HTTPException(status_code=400, detail="빈 파일은 업로드할 수 없습니다.")

        # 3. Redis 브로커에는 바이너리 대신 파일 경로(`upload_path`)만 넘겨 큐 부하 최소화
        task = compress_image_task.delay(
            input_path=upload_path,
            quality=quality,
            max_width=max_width,
            max_height=max_height,
            strip_metadata=strip_metadata,
            output_format=output_format,
        )
        enqueued = True

        return TaskResponse(
            task_id=task.id,
            status_url=f"/api/status/{task.id}",
        )
    finally:
        await file.close()
        # Celery 큐 등록까지 성공한 경우에만 워커가 삭제를 책임지며,
        # 그 전에 예외가 발생했다면 API 핸들러가 즉시 임시 파일을 정리한다.
        if not enqueued:
            _remove_file_quietly(upload_path)


@router.get("/status/{task_id}", response_model=TaskStatusResponse)
async def get_status(task_id: str) -> TaskStatusResponse:
    """
    Celery 작업 ID로 현재 압축 진행 상태 및 결과를 조회한다.

    반환되는 `status` 값:
    - `pending`: 큐 대기 중
    - `processing`: 워커에서 이미지 압축/저장 진행 중 (`progress`: 0~100)
    - `completed`: 압축 완료 (`download_url`, 원본/압축 크기, 압축 배율 포함)
    - `error`: 처리 실패 또는 결과 메타데이터 이상
    """
    _validate_task_id(task_id)
    task = AsyncResult(task_id, app=compress_image_task.app)

    if task.state in ("PENDING", "RECEIVED"):
        return StatusResponse(status="pending", progress=0)

    if task.state in ("STARTED", "PROCESSING", "RETRY"):
        info = task.info
        progress = info.get("progress") if isinstance(info, dict) else None
        return StatusResponse(
            status="processing",
            progress=progress if isinstance(progress, int) else 10,
        )

    if task.state == "SUCCESS":
        result = task.result
        # Redis 결과 데이터가 손상되었거나 예상치 못한 타입이면 가짜 기본값 대신 명시적 오류 반환
        if not isinstance(result, dict):
            logger.error("작업 결과 형식 오류 (task_id=%s, type=%s)", task_id, type(result).__name__)
            return ErrorResponse(status="error", message="작업 결과 형식이 올바르지 않습니다.")

        original_size = result.get("original_size")
        compressed_size = result.get("compressed_size")
        ratio = result.get("ratio")
        if (
            not isinstance(original_size, int)
            or not isinstance(compressed_size, int)
            or not isinstance(ratio, (int, float))
        ):
            logger.error("작업 결과 필드 누락 (task_id=%s, result=%r)", task_id, result)
            return ErrorResponse(status="error", message="압축 결과 메타데이터가 누락되었습니다.")

        return CompletedResponse(
            status="completed",
            download_url=f"/api/download/{task_id}",
            original_size=original_size,
            compressed_size=compressed_size,
            ratio=float(ratio),
        )

    if task.state == "FAILURE":
        error_info = task.info
        message = (
            str(error_info.get("error"))
            if isinstance(error_info, dict) and error_info.get("error") is not None
            else str(error_info)
        )
        return ErrorResponse(status="error", message=message)

    return StatusResponse(status="pending", progress=0)


@router.get("/download/{task_id}")
async def download_image(task_id: str) -> Response:
    """
    압축이 완료된 결과 이미지를 다운로드한다.

    - `STORAGE_BACKEND="local"`인 경우 `FileResponse`를 사용해 이벤트 루프를 블로킹하지 않고
      파일을 청크 단위로 스트리밍 전송한다.
    - `STORAGE_BACKEND="minio"`인 경우 MinIO 오브젝트 스트림을 읽고 커넥션을 반드시 반환한다.
    """
    _validate_task_id(task_id)
    task = AsyncResult(task_id, app=compress_image_task.app)

    if task.state != "SUCCESS":
        raise HTTPException(status_code=404, detail="작업이 아직 완료되지 않았습니다.")

    result = task.result
    if not isinstance(result, dict):
        raise HTTPException(status_code=500, detail="압축 결과 정보를 읽을 수 없습니다.")

    raw_filename = result.get("filename")
    filename = raw_filename if isinstance(raw_filename, str) else "compressed.jpg"
    ext = "png" if filename.endswith(".png") else "jpg"
    content_type = "image/png" if ext == "png" else "image/jpeg"
    download_name = f"compressed_{task_id[:8]}.{ext}"

    if settings.STORAGE_BACKEND == "minio":
        from minio.error import S3Error

        minio_client = get_minio_client()
        minio_response = None
        try:
            object_name = f"{task_id}/{filename}"
            minio_response = minio_client.get_object(settings.MINIO_BUCKET_NAME, object_name)
            image_data = minio_response.read()
        except S3Error as exc:
            logger.warning("MinIO 다운로드 실패 (task_id=%s): %s", task_id, exc)
            raise HTTPException(status_code=404, detail="파일을 찾을 수 없습니다.")
        finally:
            # 예외 발생 여부와 무관하게 HTTP 응답 소켓을 닫고 커넥션 풀에 반환한다.
            if minio_response is not None:
                minio_response.close()
                minio_response.release_conn()

        return Response(
            content=image_data,
            media_type=content_type,
            headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
        )

    # `realpath`로 정규화하여 결과 디렉토리(`RESULT_DIR`) 바깥으로 벗어나는 경로를 이중 차단
    base_dir = os.path.realpath(settings.RESULT_DIR)
    filepath = os.path.realpath(os.path.join(base_dir, task_id, filename))
    if not filepath.startswith(base_dir + os.sep):
        raise HTTPException(status_code=400, detail="잘못된 파일 경로입니다.")
    if not os.path.isfile(filepath):
        raise HTTPException(status_code=404, detail="파일을 찾을 수 없습니다.")

    return FileResponse(
        path=filepath,
        media_type=content_type,
        filename=download_name,
    )
