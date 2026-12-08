/**
 * JPEG 압축 품질(1~100) 조절 슬라이더 및 품질 구간 안내 컴포넌트.
 *
 * - 사용자가 품질 수치를 직관적으로 선택할 수 있도록 4개 구간별 용도 프리셋을 함께 표시한다.
 * - 출력 포맷이 무손실(PNG)로 선택되어 `disabled=true`일 때는 슬라이더를 잠그고 "무손실" 안내를 띄운다.
 */

import React from 'react';

interface QualitySliderProps {
  /** 현재 선택된 JPEG 품질 값 (1~100) */
  value: number;
  /** 슬라이더 값 변경 콜백 */
  onChange: (value: number) => void;
  /** PNG 등 무손실 포맷 선택 시 슬라이더 비활성화 여부 */
  disabled?: boolean;
}

interface QualityPreset {
  label: string;
  desc: string;
}

/**
 * 품질 수치 구간에 맞는 추천 라벨과 설명을 반환한다.
 */
function getQualityPreset(value: number): QualityPreset {
  if (value >= 90) return { label: '고품질', desc: '사진 보관용' };
  if (value >= 75) return { label: '웹 최적', desc: '웹 게시 권장' };
  if (value >= 60) return { label: '썸네일', desc: '미리보기용' };
  return { label: '극단 압축', desc: '최대 압축' };
}

export const QualitySlider: React.FC<QualitySliderProps> = ({
  value,
  onChange,
  disabled = false,
}) => {
  const preset = getQualityPreset(value);

  return (
    <div className="quality-slider">
      <div className="slider-header">
        <span className="slider-label">압축 품질</span>
        <span className="slider-value">{disabled ? '무손실' : value}</span>
      </div>
      <input
        type="range"
        min={1}
        max={100}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        disabled={disabled}
        className="slider-input"
      />
      <div className="slider-info">
        <span className="quality-label">{preset.label}</span>
        <span className="quality-desc">
          {disabled ? 'PNG는 무손실 압축입니다' : preset.desc}
        </span>
      </div>
      <div className="slider-labels">
        <span>낮은 품질</span>
        <span>높은 품질</span>
      </div>
    </div>
  );
};
