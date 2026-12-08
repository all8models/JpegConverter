"""
API 요청/응답 직렬화용 Pydantic 스키마 정의 모듈.

FastAPI의 `response_model`로 사용되어 OpenAPI(Swagger) 문서 생성과
응답 데이터 타입 검증을 자동으로 수행한다.
"""

from typing import Literal, Optional, Union
from pydantic import BaseModel


class TaskResponse(BaseModel):
    """비동기 압축 작업 생성(`POST /api/compress`) 직후 반환되는 응답 모델."""

    task_id: str  # Celery가 발급한 고유 작업 ID (UUID 문자열)
    status_url: str  # 클라이언트가 폴링할 상태 조회 API 경로 (`/api/status/{task_id}`)


class StatusResponse(BaseModel):
    """아직 완료되지 않은 작업(`GET /api/status/{task_id}`)의 진행 상태 응답 모델."""

    # Literal 타입을 사용하여 프론트엔드가 status 값으로 안전하게 타입 분기할 수 있도록 보장
    status: Literal["pending", "processing"]
    progress: Optional[int] = None  # 진행률 (0~100 범위 정수)


class CompletedResponse(BaseModel):
    """이미지 압축이 성공적으로 끝났을 때 반환되는 완료 응답 모델."""

    status: Literal["completed"] = "completed"
    download_url: str  # 압축 결과 파일 다운로드 URL (`/api/download/{task_id}`)
    original_size: int  # 원본 이미지 크기 (바이트)
    compressed_size: int  # 압축된 이미지 크기 (바이트)
    ratio: float  # 압축 배율 (예: 2.5 = 원본 대비 2.5배 감소)


class ErrorResponse(BaseModel):
    """압축 작업 중 예외가 발생했거나 결과 메타데이터가 손상되었을 때 반환되는 오류 응답 모델."""

    status: Literal["error"] = "error"
    message: str  # 사용자 및 클라이언트에 전달할 오류 설명 메시지


# `/api/status/{task_id}` 엔드포인트가 반환할 수 있는 판별 유니온(Discriminated Union) 타입
# `status` 필드 값("pending" | "processing" | "completed" | "error")으로 응답 형태를 구분한다.
TaskStatusResponse = Union[StatusResponse, CompletedResponse, ErrorResponse]
