"""Decode user media to pixels and publish a clean, bounded JPEG variant."""
import io
import warnings

from PIL import Image, ImageFilter, ImageOps, UnidentifiedImageError
from fastapi import HTTPException

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 24_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def normalize_image(data: bytes):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as source:
                if source.format not in ('JPEG', 'PNG', 'WEBP') or getattr(source, 'n_frames', 1) != 1:
                    raise HTTPException(422, 'unsupported_image')
                if source.width * source.height > MAX_PIXELS or min(source.size) < 16:
                    raise HTTPException(422, 'image_dimensions_invalid')
                source.load()
                image = ImageOps.exif_transpose(source).convert('RGBA')
                image.thumbnail((8192, 8192), Image.Resampling.LANCZOS)
                # A fresh image discards EXIF, XMP, comments and ancillary metadata.
                clean = Image.new('RGB', image.size, 'white')
                clean.paste(image, mask=image.getchannel('A'))
                output = io.BytesIO()
                clean.save(output, 'JPEG', quality=90, optimize=True, exif=b'')
                normalized = output.getvalue()
                if len(normalized) > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, 'image_too_large')
                sample = clean.resize((1, 1)).getpixel((0, 0))
                return normalized, clean.width, clean.height, '#%02x%02x%02x' % sample
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(422, 'image_dimensions_invalid')
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise HTTPException(422, 'unsupported_image')


PREVIEW_EDGE = 1280


def focal_point(image) -> tuple:
    """Where the eye goes in a picture, as percent from the left and from the top: the centre of its detail (edge energy),
    pulled halfway back to the middle so a busy corner never wins outright. Used to crop a work around its subject when
    it has to fill a frame of another shape; an artist can move it by hand."""
    small = image.convert('L').resize((48, 48), Image.Resampling.BILINEAR).filter(ImageFilter.FIND_EDGES)
    pixels = list(small.getdata())
    total = sx = sy = 0
    for index, value in enumerate(pixels):
        x, y = index % 48, index // 48
        if value < 24 or x in (0, 47) or y in (0, 47):  # flat areas and the filter's border artefacts carry no weight
            continue
        total += value
        sx += value * x
        sy += value * y
    if not total:
        return 50, 50
    cx, cy = sx / total / 47 * 100, sy / total / 47 * 100
    return max(20, min(80, round((cx + 50) / 2))), max(20, min(80, round((cy + 50) / 2)))


def image_focus(data: bytes) -> tuple:
    try:
        with Image.open(io.BytesIO(data)) as image:
            return focal_point(image)
    except (OSError, ValueError, SyntaxError):
        return 50, 50


def write_preview(source, target, edge: int = PREVIEW_EDGE) -> None:
    """A smaller copy for looking at a work on the website: long edge at most `edge` pixels. Never the original."""
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name('.' + target.name + '.tmp')
    with Image.open(source) as image:
        preview = image.convert('RGB')
        preview.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        preview.save(temp, 'JPEG', quality=80, optimize=True)
    temp.replace(target)
