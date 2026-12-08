/**
 * 드래그 앤 드롭 및 파일 선택창을 제공하는 이미지 업로드 컴포넌트.
 *
 * 서버로 불필요한 대용량/비지원 파일이 전송되지 않도록
 * 백엔드 설정(`ALLOWED_MIME_TYPES`, `MAX_FILE_SIZE=25MB`)과 동일한 규칙으로 클라이언트 사전 검증을 수행한다.
 */

import React, { useCallback, useRef, useState } from 'react';

interface FileUploaderProps {
  /** 유효성 검증을 통과한 파일이 선택되었을 때 호출되는 콜백 */
  onFileSelect: (file: File) => void;
  /** 업로드 비활성화 여부 */
  disabled?: boolean;
}

/** 백엔드 허용 목록과 일치하는 이미지 MIME 타입 */
const ALLOWED_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
/** 최대 허용 업로드 크기 (25MB) */
const MAX_SIZE = 25 * 1024 * 1024; // 25MB

/**
 * 선택한 파일의 형식과 용량을 검사한다.
 * @returns 오류가 있으면 사용자 안내 메시지, 통과하면 `null`
 */
function validateImageFile(file: File): string | null {
  if (!ALLOWED_TYPES.includes(file.type)) {
    return 'JPEG, PNG, WebP 파일만 업로드 가능합니다.';
  }
  if (file.size > MAX_SIZE) {
    return '파일 크기는 25MB를 초과할 수 없습니다.';
  }
  return null;
}

export const FileUploader: React.FC<FileUploaderProps> = ({
  onFileSelect,
  disabled = false,
}) => {
  const [isDragging, setIsDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  /** 파일 검증 후 통과 시에만 부모 콜백으로 전달한다. */
  const handleFile = useCallback(
    (file: File) => {
      if (disabled) return;
      const validationError = validateImageFile(file);
      if (validationError) {
        setError(validationError);
        return;
      }
      setError(null);
      onFileSelect(file);
    },
    [disabled, onFileSelect],
  );

  /** 드래그한 파일을 드롭존에 내려놓았을 때 첫 번째 파일을 처리한다. */
  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setIsDragging(false);
      if (disabled) return;
      const file = e.dataTransfer.files[0];
      if (file) handleFile(file);
    },
    [disabled, handleFile],
  );

  /** 브라우저 기본 동작(파일 직접 열기)을 막고 드래그 하이라이트를 켠다. */
  const handleDragOver = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      if (!disabled) {
        setIsDragging(true);
      }
    },
    [disabled],
  );

  const handleDragLeave = useCallback(() => {
    setIsDragging(false);
  }, []);

  /** 드롭존 클릭 시 숨겨진 `<input type="file">` 창을 연다. */
  const handleClick = () => {
    if (!disabled) {
      inputRef.current?.click();
    }
  };

  /**
   * 파일 입력 변경 핸들러.
   * 같은 파일을 취소 후 다시 선택해도 `onChange`가 정상 발화되도록 input value를 빈 문자열로 초기화한다.
   */
  const handleInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) handleFile(file);
    e.target.value = '';
  };

  return (
    <div
      className={`file-uploader ${isDragging ? 'dragging' : ''} ${disabled ? 'disabled' : ''}`}
      onDrop={handleDrop}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onClick={handleClick}
    >
      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        onChange={handleInputChange}
        hidden
        disabled={disabled}
      />
      <div className="uploader-content">
        <div className="uploader-icon">📁</div>
        <p className="uploader-text">
          {isDragging
            ? '여기에 파일을 놓으세요'
            : '이미지를 드래그하거나 클릭하여 업로드'}
        </p>
        <p className="uploader-hint">
          JPEG, PNG, WebP (최대 25MB)
        </p>
      </div>
      {error && <p className="uploader-error">{error}</p>}
    </div>
  );
};
