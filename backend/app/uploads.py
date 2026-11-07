import asyncio
import io
import warnings
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError

from .store import safe_name


MAX_IMAGE_BYTES = 12 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 25_000_000


def normalize_image(content: bytes) -> bytes:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(content)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"}:
                    raise ValueError("仅支持 JPG、PNG、WebP 图片")
                image.load()
                upright = ImageOps.exif_transpose(image)
                if upright.mode in {"RGBA", "LA", "P"}:
                    rgba = upright.convert("RGBA")
                    canvas = Image.new("RGB", rgba.size, "white")
                    canvas.paste(rgba, mask=rgba.getchannel("A"))
                    upright = canvas
                else:
                    upright = upright.convert("RGB")
                upright.thumbnail((2800, 2800))
                buffer = io.BytesIO()
                upright.save(buffer, format="JPEG", quality=92)
                return buffer.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise ValueError("图片损坏或像素过大（上限2500万像素）") from None


async def read_images(files: list[UploadFile], maximum: int = 20) -> list[dict]:
    if not 1 <= len(files) <= maximum:
        raise HTTPException(400, f"请选择1至{maximum}张图片")
    prepared = []
    total_bytes = 0
    for upload in files:
        content = await upload.read(MAX_IMAGE_BYTES + 1)
        await upload.close()
        total_bytes += len(content)
        if len(content) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "单张图片不能超过12MB")
        if total_bytes > 100 * 1024 * 1024:
            raise HTTPException(413, "一次上传的图片合计不能超过100MB")
        try:
            normalized = await asyncio.to_thread(normalize_image, content)
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        prepared.append({"name": (upload.filename or "image.jpg").replace("\\", "/").split("/")[-1], "original": content, "normalized": normalized})
    return prepared


def save_images(folder: Path, prepared: list[dict], root: Path) -> list[dict]:
    images = []
    for page, image in enumerate(prepared, start=1):
        original_path = folder / "originals" / f"{page:03d}_{safe_name(image['name'])}"
        normalized_path = folder / "images" / f"{page:03d}.jpg"
        original_path.parent.mkdir(parents=True, exist_ok=True)
        normalized_path.parent.mkdir(parents=True, exist_ok=True)
        original_path.write_bytes(image["original"])
        normalized_path.write_bytes(image["normalized"])
        images.append({"page": page, "name": image["name"], "path": normalized_path.relative_to(root).as_posix(), "original": original_path.relative_to(root).as_posix()})
    return images
