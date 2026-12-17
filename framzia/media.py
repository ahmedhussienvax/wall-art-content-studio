import os
import tempfile
import warnings
from pathlib import Path

from PIL import Image, ImageOps

from .storage import digest_bytes

MAX_SOURCE_BYTES = 40 * 1024 * 1024
MAX_SOURCE_PIXELS = 30_000_000


def _direct_path(path):
    candidate = Path(path).absolute()
    if ".." in candidate.parts:
        raise ValueError("Image paths must not contain parent traversal.")
    for component in (candidate, *candidate.parents):
        if component.is_symlink() or component.is_junction():
            raise ValueError("Image paths must not contain symlinks or junctions.")
    return candidate


def _output_path(source, destination):
    destination = _direct_path(destination)
    if source.resolve() == destination.resolve():
        raise ValueError("A derivative cannot overwrite its source image.")
    if destination.exists() and os.path.samefile(source, destination):
        raise ValueError("A derivative cannot overwrite a hard link to its source.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    return destination


def _read_image(source):
    if not 0 < source.stat().st_size <= MAX_SOURCE_BYTES:
        raise ValueError("Source image must be between 1 byte and 40 MiB.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            return _decode_image(source)
        except (Image.DecompressionBombWarning, Image.DecompressionBombError) as error:
            raise ValueError("Source image exceeds the safe decoded image limit.") from error


def _decode_image(source):
    with Image.open(source) as original:
        if original.width * original.height > MAX_SOURCE_PIXELS:
            raise ValueError("Source image exceeds the 30 megapixel limit.")
        if getattr(original, "n_frames", 1) != 1:
            raise ValueError("Animated images require a separately approved static image.")
        if original.mode not in {"RGB", "RGBA", "L", "LA", "P"}:
            raise ValueError("Convert this image to an approved RGB master before export.")
        upright = ImageOps.exif_transpose(original)
        mode = "RGBA" if "A" in upright.getbands() or "transparency" in upright.info else "RGB"
        prepared = upright.convert(mode)
        metadata = {key: upright.info[key] for key in ("icc_profile", "exif") if upright.info.get(key)}
    return prepared, metadata


def _resized(image, max_width):
    resized = image.copy()
    if resized.width > max_width:
        height = max(1, round(resized.height * max_width / resized.width))
        resized = resized.resize((max_width, height), Image.Resampling.LANCZOS)
    return resized


def _jpeg_image(image):
    if image.mode != "RGBA":
        return image.convert("RGB")
    background = Image.new("RGB", image.size, "#f0ede6")
    background.paste(image, mask=image.getchannel("A"))
    return background


def _save_derivative(image, destination, encoding, metadata):
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".image-", suffix=".tmp", delete=False) as stream:
        pending = Path(stream.name)
    try:
        image.save(pending, format=encoding, quality=84, **metadata)
        pending.replace(destination)
    finally:
        pending.unlink(missing_ok=True)
    content = destination.read_bytes()
    return {"path": str(destination), "src": destination.name, "width": image.width,
            "height": image.height, "format": encoding.lower(), "bytes": len(content),
            "sha256": digest_bytes(content)}


def optimize_image(source, destination, max_width=1600):
    """Create a web derivative; the source bytes and displayed aspect ratio are preserved."""
    if not isinstance(max_width, int) or isinstance(max_width, bool) or not 1 <= max_width <= 16000:
        raise ValueError("Image width must be an integer between 1 and 16000.")
    source = _direct_path(source)
    destination = _output_path(source, destination)
    encoding = {".webp": "WEBP", ".jpg": "JPEG", ".jpeg": "JPEG"}.get(destination.suffix.lower())
    if not encoding:
        raise ValueError("Web derivatives must use .webp, .jpg or .jpeg.")
    prepared, metadata = _read_image(source)
    resized = _resized(prepared, max_width)
    if encoding == "JPEG":
        resized = _jpeg_image(resized)
    return _save_derivative(resized, destination, encoding, metadata)


def _og_image(image):
    fitted = image.copy()
    fitted.thumbnail((1200, 630), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (1200, 630), "#f0ede6")
    canvas.paste(_jpeg_image(fitted), ((1200 - fitted.width) // 2, (630 - fitted.height) // 2))
    return canvas


def prepare_web_images(source, destination):
    """Export responsive artwork and a letterboxed social image, never cropping the art.

    Returned src fields are filenames relative to destination, ready for a caller's
    publishing URL prefix. EXIF orientation is baked into derivatives only.
    """
    source = _direct_path(source)
    destination = _direct_path(destination)
    if destination == source or (destination.exists() and not destination.is_dir()):
        raise ValueError("Responsive image destination must be a separate directory.")
    prepared, metadata = _read_image(source)
    widths = sorted({min(width, prepared.width) for width in (480, 960, 1600)})
    files = []
    for width in widths:
        path = _output_path(source, destination / f"hero-{width}.webp")
        files.append(_save_derivative(_resized(prepared, width), path, "WEBP", metadata))
    largest = files[-1]
    hero = {key: largest[key] for key in ("src", "width", "height")}
    hero["srcset"] = ", ".join(f"{record['src']} {record['width']}w" for record in files)
    path = _output_path(source, destination / "og-image.jpg")
    social = _save_derivative(_og_image(prepared), path, "JPEG", metadata)
    files.append(social)
    return {"hero": hero, "og": {key: social[key] for key in ("src", "width", "height")}, "files": files}
