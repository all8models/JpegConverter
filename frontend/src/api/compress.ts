/**
 * 백엔드 이미지 압축 API 통신 클라이언트 및 런타임 응답 검증 모듈.
 *
 * 설계 포인트:
 * - 모든 API 경로는 상대 경로(`/api`)를 사용하여 개발(Vite 프록시)과
 *   운영(FastAPI 정적 서빙) 환경 모두에서 추가 설정 없이 동일하게 동작한다.
 * - 서버에서 넘어온 JSON 응답(`unknown`)은 타입 단언(`as`)으로 믿지 않고
 *   런타임 검증 함수(`parseTaskResponse`, `parseTaskStatusResponse`)로 구조를 확인한다.
 */

import axios, { type AxiosProgressEvent } from 'axios';

/** 개발/운영 공통 API 베이스 경로 */
const API_BASE = '/api';

/** 서버에서 지원하는 출력 이미지 포맷 */
export type OutputFormat = 'jpeg' | 'png';

/** 압축 요청 시 백엔드 FormData로 전송할 옵션 파라미터 */
export interface CompressParams {
  quality: number;
  max_width?: number;
  max_height?: number;
  strip_metadata: boolean;
  output_format: OutputFormat;
}

/** `POST /api/compress` 성공 응답 모델 */
export interface TaskResponse {
  task_id: string;
  status_url: string;
}

/** 작업 대기(`pending`) 또는 처리 중(`processing`) 상태 응답 모델 */
export interface StatusResponse {
  status: 'pending' | 'processing';
  progress?: number;
}

/** 압축 완료(`completed`) 상태 응답 모델 */
export interface CompletedResponse {
  status: 'completed';
  download_url: string;
  original_size: number;
  compressed_size: number;
  ratio: number;
}

/** 작업 실패(`error`) 상태 응답 모델 */
export interface ErrorResponse {
  status: 'error';
  message: string;
}

/** 상태 조회 API가 반환하는 판별 유니온(Discriminated Union) 타입 */
export type TaskStatusResponse = StatusResponse | CompletedResponse | ErrorResponse;

/** 파일 업로드 요청 시 취소(`AbortSignal`)와 진행률 콜백을 전달하기 위한 옵션 */
export interface UploadOptions {
  signal?: AbortSignal;
  onUploadProgress?: (percent: number) => void;
}

/**
 * 전달된 값이 null·배열이 아닌 일반 객체(Record)인지 검사하는 타입 가드.
 */
function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * `POST /api/compress` 응답 데이터를 런타임에 검증하고 `TaskResponse`로 정규화한다.
 * 예상 필드가 누락되었거나 타입이 다르면 즉시 예외를 발생시켜 잘못된 상태 전이를 막는다.
 */
function parseTaskResponse(data: unknown): TaskResponse {
  if (
    isRecord(data) &&
    typeof data.task_id === 'string' &&
    typeof data.status_url === 'string'
  ) {
    return {
      task_id: data.task_id,
      status_url: data.status_url,
    };
  }
  throw new Error('서버의 작업 생성 응답 형식이 올바르지 않습니다.');
}

/**
 * `GET /api/status/{taskId}` 응답 데이터를 `status` 판별자 기준으로 검증한다.
 */
function parseTaskStatusResponse(data: unknown): TaskStatusResponse {
  if (!isRecord(data) || typeof data.status !== 'string') {
    throw new Error('서버의 상태 응답 형식이 올바르지 않습니다.');
  }

  if (data.status === 'pending' || data.status === 'processing') {
    const progress = typeof data.progress === 'number' ? data.progress : undefined;
    return { status: data.status, progress };
  }

  if (
    data.status === 'completed' &&
    typeof data.download_url === 'string' &&
    typeof data.original_size === 'number' &&
    typeof data.compressed_size === 'number' &&
    typeof data.ratio === 'number'
  ) {
    return {
      status: 'completed',
      download_url: data.download_url,
      original_size: data.original_size,
      compressed_size: data.compressed_size,
      ratio: data.ratio,
    };
  }

  if (data.status === 'error' && typeof data.message === 'string') {
    return {
      status: 'error',
      message: data.message,
    };
  }

  throw new Error('알 수 없는 작업 상태 응답입니다.');
}

/**
 * Axios 오류, 일반 Error 객체, 알 수 없는 예외에서 사용자에게 보여줄 메시지를 안전하게 추출한다.
 * FastAPI의 HTTPException(`detail`)과 커스텀 오류(`message`)를 순서대로 확인한다.
 */
export function extractApiErrorMessage(err: unknown, fallback: string): string {
  if (axios.isAxiosError(err)) {
    const payload = err.response?.data;
    if (isRecord(payload)) {
      if (typeof payload.detail === 'string' && payload.detail.length > 0) {
        return payload.detail;
      }
      if (typeof payload.message === 'string' && payload.message.length > 0) {
        return payload.message;
      }
    }
    return err.message || fallback;
  }
  if (err instanceof Error && err.message.length > 0) {
    return err.message;
  }
  return fallback;
}

/**
 * 이미지 파일과 압축 옵션을 `multipart/form-data`로 백엔드에 업로드하여 비동기 작업을 시작한다.
 *
 * @param file 사용자가 선택한 원본 이미지 파일
 * @param params 압축 품질, 리사이즈 치수, EXIF 제거 여부, 출력 포맷
 * @param options 요청 취소용 `AbortSignal` 및 업로드 진행률 콜백
 * @returns 생성된 작업 ID와 상태 조회 URL
 */
export async function uploadAndCompress(
  file: File,
  params: CompressParams,
  options?: UploadOptions,
): Promise<TaskResponse> {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('quality', String(params.quality));
  formData.append('strip_metadata', String(params.strip_metadata));
  formData.append('output_format', params.output_format);

  // 선택적 리사이즈 파라미터는 양수 값이 지정된 경우에만 전송
  if (params.max_width) {
    formData.append('max_width', String(params.max_width));
  }
  if (params.max_height) {
    formData.append('max_height', String(params.max_height));
  }

  const onProgress = options?.onUploadProgress;
  // FormData를 전달하면 Axios가 boundary가 포함된 Content-Type 헤더를 자동 설정한다.
  const response = await axios.post<unknown>(`${API_BASE}/compress`, formData, {
    signal: options?.signal,
    onUploadProgress: onProgress
      ? (event: AxiosProgressEvent) => {
          if (event.total && event.total > 0) {
            onProgress(Math.round((event.loaded / event.total) * 100));
          }
        }
      : undefined,
  });

  return parseTaskResponse(response.data);
}

/**
 * 작업 ID에 해당하는 현재 압축 상태(대기/처리 중/완료/오류)를 단건 조회한다.
 */
export async function checkStatus(
  taskId: string,
  signal?: AbortSignal,
): Promise<TaskStatusResponse> {
  const response = await axios.get<unknown>(`${API_BASE}/status/${taskId}`, {
    signal,
  });
  return parseTaskStatusResponse(response.data);
}

/**
 * 압축 결과 파일을 직접 내려받을 수 있는 다운로드 URL을 반환한다.
 */
export function getDownloadUrl(taskId: string): string {
  return `${API_BASE}/download/${taskId}`;
}

/**
 * 바이트 단위 파일 크기를 사람이 읽기 쉬운 단위(`B`, `KB`, `MB`, `GB`) 문자열로 변환한다.
 * 0 이하이거나 유한하지 않은 값이 들어와도 `NaN`이나 `undefined` 단위가 나오지 않도록 방어한다.
 */
export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const i = Math.min(
    Math.floor(Math.log(bytes) / Math.log(1024)),
    units.length - 1,
  );
  return `${(bytes / Math.pow(1024, i)).toFixed(1)} ${units[i]}`;
}
