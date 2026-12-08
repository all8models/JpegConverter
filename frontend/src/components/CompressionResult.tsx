/**
 * 이미지 압축 완료 후 원본/압축 용량 통계, 절감률, 다운로드 링크를 표시하는 결과 컴포넌트.
 */

import React from 'react';
import type { CompletedResponse } from '../api/compress';

interface CompressionResultProps {
  /** 백엔드에서 전달받은 완료 통계 정보 */
  result: CompletedResponse;
  /** 압축 결과 파일 다운로드 URL (`/api/download/{taskId}`) */
  downloadUrl: string;
  /** 바이트를 읽기 쉬운 문자열로 변환하는 포매터 */
  formatFileSize: (bytes: number) => string;
  /** 원본 이미지 미리보기 Object URL */
  originalPreview?: string;
  /** 새 이미지 압축 화면으로 되돌리는 초기화 콜백 */
  onReset: () => void;
}

export const CompressionResult: React.FC<CompressionResultProps> = ({
  result,
  downloadUrl,
  formatFileSize,
  originalPreview,
  onReset,
}) => {
  // 원본 크기가 0 이하일 때 0으로 나누기(`NaN%`)가 발생하지 않도록 방어
  const savingsRaw =
    result.original_size > 0
      ? (1 - result.compressed_size / result.original_size) * 100
      : 0;
  // 이미 최적화된 파일을 고품질/PNG로 변환해 용량이 늘어난 경우 음수 대신 "+X.X% 증가"로 명확히 표기
  const savingsLabel =
    savingsRaw < 0
      ? `+${Math.abs(savingsRaw).toFixed(1)}% 증가`
      : `${savingsRaw.toFixed(1)}% 절감`;

  return (
    <div className="compression-result">
      <h3>압축 결과</h3>

      <div className="result-comparison">
        {originalPreview && (
          <div className="result-image">
            <img src={originalPreview} alt="원본" />
            <span>원본 ({formatFileSize(result.original_size)})</span>
          </div>
        )}
      </div>

      <div className="result-stats">
        <div className="stat-item">
          <span className="stat-label">원본 크기</span>
          <span className="stat-value">{formatFileSize(result.original_size)}</span>
        </div>
        <div className="stat-item">
          <span className="stat-label">압축 후</span>
          <span className="stat-value highlight">
            {formatFileSize(result.compressed_size)}
          </span>
        </div>
        <div className="stat-item">
          <span className="stat-label">압축률</span>
          <span className="stat-value accent">
            {result.ratio}배 ({savingsLabel})
          </span>
        </div>
      </div>

      <div className="result-actions">
        {/* 서버 Content-Disposition 헤더와 함께 download 속성으로 즉시 파일 저장 유도 */}
        <a
          href={downloadUrl}
          className="btn btn-primary"
          download
        >
          ⬇ 압축 파일 다운로드
        </a>
        <button type="button" className="btn btn-secondary" onClick={onReset}>
          새 이미지 압축
        </button>
      </div>
    </div>
  );
};
