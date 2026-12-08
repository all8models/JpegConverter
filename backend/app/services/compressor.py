"""
Pillow 기반 이미지 디코딩, 색상 모드 정규화, 리사이즈 및 압축 모듈.

핵심 설계:
- 이미지를 메모리에 1회만 디코딩(`compress_image_with_info`)하여 원본 메타데이터 추출과
  압축 인코딩을 동시에 처리하므로 CPU·메모리 낭비를 줄인다.
- EXIF 제거 옵션이 켜져 있어도 스마트폰 촬영 사진의 회전(Orientation) 정보가 깨지지 않도록
  픽셀을 먼저 정방향으로 회전(`exif_transpose`)한 뒤 저장한다.
- 투명도(알파 채널)가 포함된 이미지를 JPEG로 저장할 때는 흰색 배경과 합성하여
  검은 배경 깨짐을 방지하고, PNG 출력일 때는 투명도를 그대로 유지한다.
"""

from dataclasses import dataclass
import io
from typing import Literal, Optional, TypedDict
from PIL import Image, ImageOps

# 지원되는 출력 이미지 포맷 타입
OutputFormat = Literal["jpeg", "png"]


class ImageInfo(TypedDict):
    """원본 이미지에서 추출하는 기본 메타데이터 구조."""

    width: int  # 원본 가로 픽셀 크기
    height: int  # 원본 세로 픽셀 크기
    format: Optional[str]  # Pillow가 식별한 원본 포맷 (예: "JPEG", "PNG", "WEBP")
    mode: str  # Pillow 색상 모드 (예: "RGB", "RGBA", "CMYK", "P")
    size: int  # 원본 바이너리 바이트 수


@dataclass(frozen=True)
class CompressionOutput:
    """단일 디코딩 압축 작업의 불변 결과 컨테이너."""

    compressed_bytes: bytes  # 압축 완료된 이미지 바이너리
    original_info: ImageInfo  # 리사이즈/변환 이전 원본 이미지의 메타 정보


def _has_alpha(img: Image.Image) -> bool:
    """
    이미지가 투명도(알파 채널 또는 팔레트 투명 인덱스)를 포함하는지 판별한다.

    Args:
        img: 열린 Pillow Image 객체

    Returns:
        알파 채널이나 투명 인덱스가 존재하면 True
    """
    return "A" in img.getbands() or (img.mode == "P" and "transparency" in img.info)


def _normalize_mode(img: Image.Image, output_format: OutputFormat) -> Image.Image:
    """
    출력 포맷이 지원하는 색상 모드로 이미지를 안전하게 변환한다.

    - JPEG 출력: 투명도 지원이 없으므로 알파 채널이 있으면 흰색 배경 `(255, 255, 255)`에
      합성하여 RGB로 변환하고, 그 외 비-RGB 모드(예: CMYK, L, P)도 RGB로 맞춘다.
    - PNG 출력: RGBA/LA/P의 투명도를 보존해야 하므로 호환되지 않는 모드(예: CMYK)만 RGB로 변환한다.
    """
    if output_format == "jpeg":
        if _has_alpha(img):
            # 알파 마스크를 사용해 투명 영역을 흰색으로 채운 뒤 RGB 캔버스에 합성한다.
            rgba = img.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            return background
        if img.mode != "RGB":
            return img.convert("RGB")
        return img

    # PNG는 RGB/RGBA/L/LA/P 모드를 직접 저장할 수 있어 불필요한 알파 손실을 막는다.
    if img.mode not in ("RGB", "RGBA", "L", "LA", "P"):
        return img.convert("RGB")
    return img


def compress_image_with_info(
    input_stream: bytes,
    quality: int = 75,
    max_size: Optional[tuple[int, int]] = None,
    strip_metadata: bool = True,
    output_format: OutputFormat = "jpeg",
) -> CompressionOutput:
    """
    원본 이미지를 1회만 디코딩하여 메타 정보 수집과 포맷별 압축을 함께 수행한다.

    Args:
        input_stream: 업로드된 원본 이미지의 전체 바이트
        quality: JPEG 인코딩 품질 (1~100, 낮을수록 파일 크기가 작아지지만 화질 저하)
        max_size: `(max_width, max_height)` 지정 시 종횡비를 유지한 채 축소 (확대 안 함)
        strip_metadata: True이면 EXIF 등 메타데이터를 제거하되 회전은 픽셀에 반영
        output_format: 최종 출력 포맷 (`"jpeg"` 또는 `"png"`)

    Returns:
        압축된 바이트와 원본 이미지 정보를 담은 `CompressionOutput`
    """
    # `with` 컨텍스트 매니저로 파일 핸들/디코더 버퍼가 누수 없이 즉시 해제되도록 보장한다.
    with Image.open(io.BytesIO(input_stream)) as opened:
        # 리사이즈·모드 변환 전에 원본 해상도 및 포맷 정보를 먼저 기록한다.
        original_info: ImageInfo = {
            "width": opened.width,
            "height": opened.height,
            "format": opened.format,
            "mode": opened.mode,
            "size": len(input_stream),
        }

        # 메타데이터 보존 옵션(`strip_metadata=False`)일 때 다시 넣을 원본 EXIF 바이트 추출
        raw_exif = opened.info.get("exif")
        exif_bytes = raw_exif if isinstance(raw_exif, bytes) else None

        # EXIF를 제거할 경우 Orientation 태그도 함께 사라져 사진이 옆으로 눕는 문제를 막기 위해
        # 제거 모드에서는 먼저 `exif_transpose`로 픽셀 자체를 정방향으로 회전시켜 둔다.
        img: Image.Image = ImageOps.exif_transpose(opened) if strip_metadata else opened

        # 출력 포맷(JPEG/PNG)에 맞춰 색상 모드 정규화 및 알파 처리
        img = _normalize_mode(img, output_format)

        # 최대 해상도가 지정된 경우 Lanczos 리샘플링으로 고화질 비율 유지 축소
        if max_size:
            img.thumbnail(max_size, Image.Resampling.LANCZOS)

        output = io.BytesIO()
        if output_format == "jpeg":
            # JPEG 저장 시 `optimize=True`(허프만 테이블 최적화)와 `progressive=True`(점진적 렌더링)를 적용한다.
            if not strip_metadata and exif_bytes is not None:
                img.save(
                    output,
                    format="JPEG",
                    quality=quality,
                    optimize=True,
                    progressive=True,
                    exif=exif_bytes,
                )
            else:
                img.save(
                    output,
                    format="JPEG",
                    quality=quality,
                    optimize=True,
                    progressive=True,
                )
        else:
            # PNG는 무손실 포맷이므로 `quality` 대신 최대 zlib 압축(`compress_level=9`)과 `optimize=True`를 사용한다.
            if not strip_metadata and exif_bytes is not None:
                img.save(
                    output,
                    format="PNG",
                    optimize=True,
                    compress_level=9,
                    exif=exif_bytes,
                )
            else:
                img.save(
                    output,
                    format="PNG",
                    optimize=True,
                    compress_level=9,
                )

        return CompressionOutput(
            compressed_bytes=output.getvalue(),
            original_info=original_info,
        )


def compress_image(
    input_stream: bytes,
    quality: int = 75,
    max_size: Optional[tuple[int, int]] = None,
    strip_metadata: bool = True,
    output_format: OutputFormat = "jpeg",
) -> bytes:
    """
    단독 호출 호환성을 위한 이미지 압축 래퍼 함수.

    내부적으로 `compress_image_with_info`를 호출한 뒤 압축 결과 바이트만 반환한다.
    """
    return compress_image_with_info(
        input_stream=input_stream,
        quality=quality,
        max_size=max_size,
        strip_metadata=strip_metadata,
        output_format=output_format,
    ).compressed_bytes


def get_image_info(image_bytes: bytes) -> ImageInfo:
    """
    이미지 바이너리를 열어 너비, 높이, 포맷, 색상 모드, 바이트 크기를 조회한다.

    Args:
        image_bytes: 조회할 이미지의 원본 바이트

    Returns:
        `ImageInfo` 딕셔너리
    """
    with Image.open(io.BytesIO(image_bytes)) as img:
        return {
            "width": img.width,
            "height": img.height,
            "format": img.format,
            "mode": img.mode,
            "size": len(image_bytes),
        }
