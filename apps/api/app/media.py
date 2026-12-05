"""Decode user media to pixels and publish a clean, bounded JPEG variant."""
import io
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError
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
