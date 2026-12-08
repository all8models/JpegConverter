/**
 * 업로드 및 서버 비동기 압축 진행률을 시각적으로 표시하는 프로그레스 바 컴포넌트.
 */

import React from 'react';
import type { CompressionStatus } from '../hooks/useCompression';

interface ProgressBarProps {
  /** 현재 진행률 (내부에서 0~100 범위 정수로 보정하여 표시) */
  progress: number;
  /** `idle`을 제외한 활성 상태 */
  status: Exclude<CompressionStatus, 'idle'>;
}

/** 상태별 사용자 안내 문구 매핑 (렌더마다 재생성하지 않도록 모듈 스코프에 고정) */
const STATUS_TEXT: Record<Exclude<CompressionStatus, 'idle'>, string> = {
  uploading: '파일 업로드 중...',
  processing: '이미지 압축 중...',
  completed: '압축 완료!',
  error: '오류 발생',
};

export const ProgressBar: React.FC<ProgressBarProps> = ({ progress, status }) => {
  // 예상치 못한 소수점이나 범위 이탈 수치로 레이아웃이 깨지지 않도록 0~100으로 클램핑
  const clampedProgress = Math.max(0, Math.min(100, Math.round(progress)));

  return (
    <div className="progress-bar-container">
      <div className="progress-status">{STATUS_TEXT[status]}</div>
      <div className="progress-track">
        <div
          className={`progress-fill ${status === 'completed' ? 'completed' : ''} ${status === 'error' ? 'error' : ''}`}
          style={{ width: `${clampedProgress}%` }}
        />
      </div>
      <div className="progress-percentage">{clampedProgress}%</div>
    </div>
  );
};
