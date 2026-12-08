/**
 * 이미지 압축 웹서비스의 루트 컴포넌트.
 *
 * - 압축 옵션(품질, 출력 포맷 JPEG/PNG, EXIF 메타데이터 제거) 상태를 관리한다.
 * - `useCompression` 훅의 상태(`idle` | `uploading` | `processing` | `completed` | `error`)에 따라
 *   설정+업로드 화면, 진행률 화면, 결과 다운로드 화면, 오류 안내 화면을 전환한다.
 */

import React, { useCallback, useState } from 'react';
import type { OutputFormat } from './api/compress';
import { CompressionResult } from './components/CompressionResult';
import { FileUploader } from './components/FileUploader';
import { ProgressBar } from './components/ProgressBar';
import { QualitySlider } from './components/QualitySlider';
import { useCompression } from './hooks/useCompression';

const App: React.FC = () => {
  // 사용자 압축 옵션 상태 (기본값: JPEG 품질 75, EXIF 제거 활성화)
  const [quality, setQuality] = useState(75);
  const [outputFormat, setOutputFormat] = useState<OutputFormat>('jpeg');
  const [stripMetadata, setStripMetadata] = useState(true);

  const {
    status,
    progress,
    originalFile,
    originalPreview,
    result,
    error,
    downloadUrl,
    startCompression,
    reset,
    formatFileSize,
  } = useCompression();

  // 파일이 선택되거나 드롭되면 현재 설정된 옵션을 함께 묶어 압축 요청을 시작한다.
  const handleFileSelect = useCallback(
    (file: File) => {
      startCompression(file, {
        quality,
        strip_metadata: stripMetadata,
        output_format: outputFormat,
      });
    },
    [quality, stripMetadata, outputFormat, startCompression],
  );

  return (
    <div className="app">
      <header className="app-header">
        <h1>🖼️ 이미지 압축 서비스</h1>
        <p className="app-subtitle">
          JPEG 압축 원리를 기반으로 이미지 크기를 최적화하세요
        </p>
      </header>

      <main className="app-main">
        {/* 1. 대기 상태: 옵션 선택 패널 및 파일 업로더 표시 */}
        {status === 'idle' && (
          <div className="control-panel">
            <div className="options-section">
              {/* PNG는 무손실 포맷이라 JPEG quality 값이 적용되지 않으므로 슬라이더를 비활성화 */}
              <QualitySlider
                value={quality}
                onChange={setQuality}
                disabled={outputFormat === 'png'}
              />

              <div className="option-row">
                <label className="option-label">출력 포맷</label>
                <div className="option-toggle">
                  <button
                    type="button"
                    className={`toggle-btn ${outputFormat === 'jpeg' ? 'active' : ''}`}
                    onClick={() => setOutputFormat('jpeg')}
                  >
                    JPEG
                  </button>
                  <button
                    type="button"
                    className={`toggle-btn ${outputFormat === 'png' ? 'active' : ''}`}
                    onClick={() => setOutputFormat('png')}
                  >
                    PNG
                  </button>
                </div>
              </div>

              <div className="option-row">
                <label className="option-label">
                  <input
                    type="checkbox"
                    checked={stripMetadata}
                    onChange={(e) => setStripMetadata(e.target.checked)}
                  />
                  메타데이터(EXIF) 제거
                </label>
              </div>
            </div>

            <FileUploader onFileSelect={handleFileSelect} />
          </div>
        )}

        {/* 2. 업로드 및 서버 압축 진행 상태: 미리보기와 실시간 진행률 바 표시 */}
        {(status === 'uploading' || status === 'processing') && (
          <div className="progress-section">
            {originalPreview && (
              <div className="preview-image">
                <img src={originalPreview} alt="업로드된 이미지" />
              </div>
            )}
            {originalFile && (
              <p className="file-info">
                {originalFile.name} ({formatFileSize(originalFile.size)})
              </p>
            )}
            <ProgressBar progress={progress} status={status} />
            <button
              type="button"
              className="btn btn-secondary"
              onClick={reset}
            >
              취소
            </button>
          </div>
        )}

        {/* 3. 완료 상태: 압축 전후 용량 비교 및 다운로드 버튼 표시 */}
        {status === 'completed' && result && downloadUrl && (
          <CompressionResult
            result={result}
            downloadUrl={downloadUrl}
            formatFileSize={formatFileSize}
            originalPreview={originalPreview}
            onReset={reset}
          />
        )}

        {/* 4. 오류 상태: 실패 원인 안내 및 초기 화면 복귀 버튼 표시 */}
        {status === 'error' && (
          <div className="error-section">
            <div className="error-icon">❌</div>
            <p className="error-message">{error}</p>
            <button type="button" className="btn btn-primary" onClick={reset}>
              다시 시도
            </button>
          </div>
        )}
      </main>

      <footer className="app-footer">
        <p>
          업로드된 이미지는 압축 후 즉시 삭제됩니다. 개인정보는 안전하게 보호됩니다.
        </p>
      </footer>
    </div>
  );
};

export default App;
