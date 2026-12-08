/**
 * 이미지 업로드, 비동기 압축 폴링, 결과 미리보기 및 취소 수명주기를 통합 관리하는 React 커스텀 훅.
 *
 * 상태 전이 흐름:
 * `idle` ──(파일 선택)──▶ `uploading` (0~15%) ──(작업 등록)──▶ `processing` (15~100%)
 *   ▲                                                               │
 *   └──────(취소/초기화: reset)───────────────────────┬──────────────┴──▶ `completed` / `error`
 *
 * 동시성·메모리 안전 장치:
 * - `requestSeqRef`: 사용자가 취소 후 새 파일을 올려도 이전 비동기 응답이 현재 상태를 덮어쓰지 않도록 세대 번호로 차단한다.
 * - `abortControllerRef`: 취소(`reset`)·재시작·언마운트 시 진행 중인 HTTP 업로드/폴링 요청을 즉시 중단한다.
 * - `timeoutRef`: `setInterval` 대신 응답 완료 후 다음 타이머를 예약하는 비겹침 폴링을 사용해 느린 네트워크에서 요청이 쌓이지 않게 한다.
 * - `previewUrlRef`: `URL.createObjectURL`로 만든 임시 미리보기 Blob URL을 교체·초기화·언마운트 시 반드시 해제한다.
 */

import axios from 'axios';
import { useCallback, useEffect, useRef, useState } from 'react';
import {
  checkStatus,
  extractApiErrorMessage,
  formatFileSize,
  getDownloadUrl,
  uploadAndCompress,
  type CompletedResponse,
  type CompressParams,
} from '../api/compress';

/** 압축 워크플로우의 UI 상태 타입 */
export type CompressionStatus =
  | 'idle'
  | 'uploading'
  | 'processing'
  | 'completed'
  | 'error';

interface CompressionState {
  status: CompressionStatus;
  progress: number;
  taskId?: string;
  result?: CompletedResponse;
  error?: string;
  originalFile?: File;
  originalPreview?: string;
}

/** 폴링 중 연속 네트워크 오류가 발생했을 때 실패로 전환하기 전까지 허용할 최대 재시도 횟수 */
const MAX_POLL_ERRORS = 3;

export function useCompression() {
  const [state, setState] = useState<CompressionState>({
    status: 'idle',
    progress: 0,
  });

  // 다음 상태 폴링 타이머 핸들 (비겹침 폴링 제어용)
  const timeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // 현재 진행 중인 업로드/폴링 요청을 취소하기 위한 AbortController
  const abortControllerRef = useRef<AbortController | null>(null);
  // 브라우저 메모리에 할당된 미리보기 Object URL (누수 방지를 위해 ref로 직접 추적)
  const previewUrlRef = useRef<string | null>(null);
  // 요청 세대(Generation) 카운터: 비동기 콜백이 현재 유효한 요청인지 판별
  const requestSeqRef = useRef(0);

  /** 생성해 둔 미리보기 Blob URL을 브라우저 메모리에서 해제한다. */
  const revokePreview = useCallback(() => {
    if (previewUrlRef.current) {
      URL.revokeObjectURL(previewUrlRef.current);
      previewUrlRef.current = null;
    }
  }, []);

  /**
   * 세대 번호를 증가시켜 이후 도착할 지연 응답을 무효화하고,
   * 예약된 폴링 타이머와 진행 중인 네트워크 요청을 모두 중단한다.
   */
  const stopActiveWork = useCallback(() => {
    requestSeqRef.current += 1;
    if (timeoutRef.current !== null) {
      clearTimeout(timeoutRef.current);
      timeoutRef.current = null;
    }
    if (abortControllerRef.current) {
      abortControllerRef.current.abort();
      abortControllerRef.current = null;
    }
  }, []);

  // 컴포넌트 언마운트 시 진행 중이던 네트워크 요청, 타이머, Object URL을 모두 정리한다.
  useEffect(() => {
    return () => {
      stopActiveWork();
      revokePreview();
    };
  }, [stopActiveWork, revokePreview]);

  /**
   * 선택된 파일과 옵션으로 압축 작업을 시작하고 완료/실패 시점까지 상태를 추적한다.
   */
  const startCompression = useCallback(
    async (file: File, params: CompressParams) => {
      // 이전 작업과 이전 미리보기 리소스를 먼저 정리하고 새 세대(seq)를 발급
      stopActiveWork();
      revokePreview();

      const seq = requestSeqRef.current;
      const controller = new AbortController();
      abortControllerRef.current = controller;

      // 업로드 중/완료 화면에서 사용할 로컬 미리보기 URL 생성
      const previewUrl = URL.createObjectURL(file);
      previewUrlRef.current = previewUrl;

      setState({
        status: 'uploading',
        progress: 0,
        originalFile: file,
        originalPreview: previewUrl,
      });

      try {
        // 1단계: 파일 업로드 (전체 진행률 중 0~15% 구간을 업로드에 할당)
        const { task_id } = await uploadAndCompress(file, params, {
          signal: controller.signal,
          onUploadProgress: (percent) => {
            if (requestSeqRef.current !== seq || controller.signal.aborted) {
              return;
            }
            const scaledProgress = Math.min(15, Math.round((percent / 100) * 15));
            setState((prev) =>
              prev.status === 'uploading'
                ? { ...prev, progress: Math.max(prev.progress, scaledProgress) }
                : prev,
            );
          },
        });

        // 업로드 도중 사용자가 취소했거나 새 요청이 시작되었다면 즉시 중단
        if (requestSeqRef.current !== seq || controller.signal.aborted) {
          return;
        }

        setState((prev) => ({
          ...prev,
          status: 'processing',
          progress: Math.max(prev.progress, 15),
          taskId: task_id,
        }));

        let errorCount = 0;
        let pollCount = 0;

        /**
         * 이전 상태 조회가 끝난 뒤에야 다음 조회 타이머를 거는 재귀 폴링 스케줄러.
         * 초기 3회는 빠른 완료 체감을 위해 400ms 간격, 이후에는 서버 부하를 줄이기 위해 800ms 간격으로 조회한다.
         */
        const schedulePoll = () => {
          if (requestSeqRef.current !== seq || controller.signal.aborted) {
            return;
          }
          const delayMs = pollCount < 3 ? 400 : 800;
          pollCount += 1;

          timeoutRef.current = setTimeout(async () => {
            if (requestSeqRef.current !== seq || controller.signal.aborted) {
              return;
            }

            try {
              const result = await checkStatus(task_id, controller.signal);
              if (requestSeqRef.current !== seq || controller.signal.aborted) {
                return;
              }

              // 응답을 정상 수신했으므로 일시 오류 카운터 초기화
              errorCount = 0;

              if (result.status === 'completed') {
                abortControllerRef.current = null;
                setState((prev) => ({
                  ...prev,
                  status: 'completed',
                  progress: 100,
                  result,
                }));
                return;
              }

              if (result.status === 'error') {
                abortControllerRef.current = null;
                setState((prev) => ({
                  ...prev,
                  status: 'error',
                  error: result.message || '압축 중 오류가 발생했습니다.',
                }));
                return;
              }

              // 진행률이 역전되지 않도록 `Math.max`로 단조 증가 보장
              setState((prev) => ({
                ...prev,
                progress: Math.max(prev.progress, result.progress ?? 15),
              }));
              schedulePoll();
            } catch (err: unknown) {
              // 사용자 취소에 의한 Abort는 오류가 아니므로 조용히 종료
              if (
                axios.isCancel(err) ||
                controller.signal.aborted ||
                requestSeqRef.current !== seq
              ) {
                return;
              }

              errorCount += 1;
              if (errorCount >= MAX_POLL_ERRORS) {
                abortControllerRef.current = null;
                setState((prev) => ({
                  ...prev,
                  status: 'error',
                  error: '서버 연결이 원활하지 않습니다. 다시 시도해주세요.',
                }));
                return;
              }

              // 허용 횟수 이내의 일시적 네트워크 오류라면 다음 폴링에서 재시도
              schedulePoll();
            }
          }, delayMs);
        };

        schedulePoll();
      } catch (err: unknown) {
        if (
          axios.isCancel(err) ||
          controller.signal.aborted ||
          requestSeqRef.current !== seq
        ) {
          return;
        }
        abortControllerRef.current = null;
        setState((prev) => ({
          ...prev,
          status: 'error',
          error: extractApiErrorMessage(err, '압축 요청 중 오류가 발생했습니다.'),
        }));
      }
    },
    [stopActiveWork, revokePreview],
  );

  /** 진행 중인 작업을 취소하고 초기(`idle`) 화면으로 되돌린다. */
  const reset = useCallback(() => {
    stopActiveWork();
    revokePreview();
    setState({
      status: 'idle',
      progress: 0,
    });
  }, [stopActiveWork, revokePreview]);

  return {
    ...state,
    startCompression,
    reset,
    downloadUrl: state.taskId ? getDownloadUrl(state.taskId) : null,
    formatFileSize,
  };
}
