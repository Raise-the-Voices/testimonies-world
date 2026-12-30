"""Photo checks, and the copies the public may see.

A photo carries where and with what it was taken. Only a copy made of its
pixels goes into the public folder; the upload itself is kept untouched.
"""

import io
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, ImageCms, ImageOps

IMAGE_EXTENSIONS = frozenset({'jpg', 'jpeg', 'png', 'gif', 'webp', 'heic', 'tiff', 'bmp'})
MAX_IMAGE_PIXELS = 50_000_000

HOW_TO_FIX = ('Hidden data such as the place it was taken cannot be removed from this image. '
              'Save it as JPEG or PNG and try again, or keep it restricted.')


class CannotClean(Exception):
    """No safe public copy can be made of this image."""


def extension(name) -> str:
    return Path(name or '').suffix.lower().lstrip('.')


def is_image(name) -> bool:
    return extension(name) in IMAGE_EXTENSIONS


def _to_srgb(image):
    """Keep the colours right without keeping the camera's colour profile."""
    profile = image.info.get('icc_profile')
    if not profile or image.mode not in ('RGB', 'CMYK', 'L'):
        return image
    try:
        return ImageCms.profileToProfile(
            image, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
            ImageCms.createProfile('sRGB'), outputMode='RGB')
    except (ImageCms.PyCMSError, OSError, ValueError):
        return image


def clean_copy(source):
    """(ContentFile, extension) holding the pixels of `source` and nothing else.

    The rotation is applied, an animation becomes its first picture, and a
    camera file with several pictures inside keeps only the first.
    """
    try:
        source.seek(0)
        with Image.open(source) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise CannotClean('too many pixels')
            photo = image.format in ('JPEG', 'MPO')
            image.load()
            picture = _to_srgb(ImageOps.exif_transpose(image))
            transparent = not photo and (
                picture.mode in ('LA', 'PA', 'RGBA') or 'transparency' in picture.info)
            if picture.mode.startswith(('I', 'F')):
                # 16-bit scans: scale down instead of clipping to white.
                low, high = picture.getextrema()
                picture = picture.convert('F').point(
                    lambda v: v * (255 / max(high, 1))).convert('L')
            picture = picture.convert('RGBA' if transparent else 'RGB')
            clean = Image.new(picture.mode, picture.size)
            clean.paste(picture)
            output = io.BytesIO()
            if photo:
                clean.save(output, 'JPEG', quality=90)
            else:
                clean.save(output, 'PNG')
    except CannotClean:
        raise
    except Exception as error:  # Pillow raises many types on damaged files
        raise CannotClean(str(error)) from error
    finally:
        source.seek(0)
    return ContentFile(output.getvalue()), 'jpg' if photo else 'png'


def check_upload(upload, public):
    """Refuse a new upload that is not what its name says.

    A public image must be cleanable. An image that stays inside the team may
    be anything, a damaged photo can still be evidence.
    """
    if is_image(upload.name):
        if public:
            try:
                clean_copy(upload)
            except CannotClean as error:
                raise ValidationError(HOW_TO_FIX) from error
        return
    try:
        upload.seek(0)
        with Image.open(upload):
            pass
    except Exception:
        return
    finally:
        upload.seek(0)
    # A photo named .pdf would reach the public folder with its hidden data.
    raise ValidationError('This file is an image. Give it its image extension, for example .jpg.')
