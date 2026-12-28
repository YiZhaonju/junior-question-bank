"""图片处理：保存、缩放、按坐标裁剪、感知哈希。

坐标约定（全项目统一）：
    单位 = PDF point（1/72 英寸）
    原点 = 页面左上角
    已应用页面旋转（即用户看到的显示方向）
    矩形 = (x0, y0, x1, y1)，且 x0 < x1、y0 < y1
这样同一组坐标可在 150dpi 预览、300dpi 出图时复用，不随缩放变化。
"""
from __future__ import annotations

import io
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageOps

from app.config.paths import DATA_DIR, unique_path

ALLOWED_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}

try:  # 防止超大扫描图撑爆内存
    Image.MAX_IMAGE_PIXELS = 120_000_000
except Exception:  # pragma: no cover
    pass


def open_image(path: str | Path) -> Image.Image:
    img = Image.open(path)
    return ImageOps.exif_transpose(img)


def image_size(path: str | Path) -> tuple[int | None, int | None]:
    try:
        with Image.open(path) as img:
            return img.width, img.height
    except Exception:
        return None, None


def save_bytes(data: bytes, base_dir: Path, prefix: str, suffix: str = ".png") -> Path:
    path = unique_path(base_dir, prefix, suffix)
    path.write_bytes(data)
    return path


def normalize_to_png(
    data: bytes, base_dir: Path, prefix: str, max_side: int | None = None
) -> tuple[Path, int, int]:
    """统一转 PNG 保存，可选限制最长边。返回 (路径, 宽, 高)。"""
    with Image.open(io.BytesIO(data)) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")
        if max_side and max(img.size) > max_side:
            img.thumbnail((max_side, max_side), Image.LANCZOS)
        path = unique_path(base_dir, prefix, ".png")
        img.save(path, format="PNG", optimize=True)
        return path, img.width, img.height


def rect_to_pixels(
    rect: tuple[float, float, float, float],
    page_width_pt: float,
    page_height_pt: float,
    image_width_px: int,
    image_height_px: int,
    padding_pt: float = 0.0,
) -> tuple[int, int, int, int]:
    """把 point 坐标换算为像素框，并夹紧到图片边界内。

    纯函数，不碰磁盘，便于单元测试。
    """
    if page_width_pt <= 0 or page_height_pt <= 0:
        raise ValueError("页面尺寸无效")

    x0, y0, x1, y1 = rect
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0

    x0 -= padding_pt
    y0 -= padding_pt
    x1 += padding_pt
    y1 += padding_pt

    sx = image_width_px / page_width_pt
    sy = image_height_px / page_height_pt

    left = max(0, min(image_width_px, int(round(x0 * sx))))
    top = max(0, min(image_height_px, int(round(y0 * sy))))
    right = max(0, min(image_width_px, int(round(x1 * sx))))
    bottom = max(0, min(image_height_px, int(round(y1 * sy))))

    if right <= left:
        right = min(image_width_px, left + 1)
    if bottom <= top:
        bottom = min(image_height_px, top + 1)
    return left, top, right, bottom


def crop_image(
    src_path: str | Path,
    rect: tuple[float, float, float, float],
    page_width_pt: float,
    page_height_pt: float,
    out_path: str | Path,
    padding_pt: float = 0.0,
) -> tuple[Path, int, int]:
    """按 point 坐标从已渲染页面图上裁剪，另存为 PNG（原图不动）。"""
    with Image.open(src_path) as img:
        img = img.convert("RGB")
        box = rect_to_pixels(
            rect, page_width_pt, page_height_pt, img.width, img.height, padding_pt
        )
        cropped = img.crop(box)
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        cropped.save(out, format="PNG", optimize=True)
        return out, cropped.width, cropped.height


def to_rel_path(path: str | Path) -> str:
    p = Path(path).resolve()
    try:
        return p.relative_to(DATA_DIR).as_posix()
    except ValueError:
        return p.as_posix()


# ------------------------------------------------------------------ 感知哈希
def dhash(
    path: str | Path | BinaryIO, hash_size: int = 8, min_contrast: int = 12
) -> str | None:
    """差值哈希，用于图片重复的粗筛。

    对纯色或几乎纯色的图（空白区域、纯白底）返回 None：
    dHash 比的是相邻像素的明暗关系，全图一样亮时每个 bit 都是 0，
    任何两张空白图都会得到同一个指纹，从而被误判成「重复题」。

    `path` 也接受 BytesIO：建题前预检只在内存里出低分辨率图，不落盘，
    PIL 的 Image.open 天然支持 file-like 对象。
    """
    try:
        with Image.open(path) as img:
            img = img.convert("L").resize((hash_size + 1, hash_size), Image.LANCZOS)
            # 'L' 模式下 tobytes() 就是逐像素亮度值，与老 getdata() 等价，
            # 但不会触发 Pillow 的 DeprecationWarning（搜题/体检会算几千次指纹）。
            pixels = list(img.tobytes())
    except Exception:
        return None
    if not pixels or max(pixels) - min(pixels) < min_contrast:
        return None
    bits = []
    for row in range(hash_size):
        offset = row * (hash_size + 1)
        for col in range(hash_size):
            bits.append("1" if pixels[offset + col] > pixels[offset + col + 1] else "0")
    value = int("".join(bits), 2)
    return f"{value:0{hash_size * hash_size // 4}x}"


def hamming_hex(a: str | None, b: str | None) -> int:
    if not a or not b or len(a) != len(b):
        return 64
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except ValueError:
        return 64


def hash_similarity(a: str | None, b: str | None, bits: int = 64) -> float:
    if not a or not b:
        return 0.0
    return round(max(0.0, 1.0 - hamming_hex(a, b) / bits), 4)


def file_hash(path: str | Path, chunk: int = 1 << 20) -> str:
    """整文件 SHA256，用于重复导入检测。"""
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()
