"""Photo checks, and the copies the public may see.

A photo carries where and with what it was taken. Only a copy made of its
pixels goes into the public folder; the upload itself is kept untouched.
"""

import io
import os
import time
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files import locks
from django.core.files.base import ContentFile
from PIL import Image, ImageCms, ImageOps

IMAGE_EXTENSIONS = frozenset({'jpg', 'jpeg', 'png', 'gif', 'webp', 'heic', 'tiff', 'bmp'})

# The public copy: big enough to read, small enough for a phone. A long
# screenshot keeps most of its width, so that its text stays readable.
MAX_SIDE = 2560
MIN_SHORT_SIDE = 1440
MAX_COPY_PIXELS = 7_000_000

# What may be opened. A decoded picture takes four bytes a pixel, more while it
# is worked on. JPEG can be decoded at a half, a quarter or an eighth of its
# size; the others only whole, and WebP needs four times its size to do so.
MAX_PIXELS = {'JPEG': 120_000_000, 'MPO': 120_000_000, 'WEBP': 12_500_000}
MAX_PIXELS_OTHER = 25_000_000
# A progressive JPEG is held in memory whole, before it can be made smaller.
MAX_PROGRESSIVE_BYTES = 160_000_000

LOCK_SECONDS = 20

HOW_TO_FIX = ('Hidden data such as the place it was taken cannot be removed from this image. '
              'Save it as JPEG or PNG and try again, or keep it restricted.')


TOO_LARGE = ('This image has too many pixels. Save it as a normal (not progressive) JPEG or '
             'make it smaller and try again, or keep it restricted.')
BUSY = 'Another photo is being prepared right now. Nothing was saved. Try again in a minute.'


class CannotClean(Exception):
    """No safe public copy can be made of this image."""

    advice = HOW_TO_FIX


class TooLarge(CannotClean):
    advice = TOO_LARGE


class Busy(Exception):
    """Other images take too long. Says nothing about this one."""

    advice = BUSY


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


@contextmanager
def _one_at_a_time():
    """Two big photos at once could use up the server's memory.

    The lock is on a folder that the web server and the commands share. It is
    held only while pixels are worked on, never while waiting for the database
    or for a second lock, and ends with the process that holds it.
    """
    folder = Path(settings.SENSITIVE_MEDIA_ROOT)
    folder.mkdir(parents=True, exist_ok=True)
    handle = os.open(folder, os.O_RDONLY)
    try:
        give_up = time.monotonic() + LOCK_SECONDS
        while not locks.lock(handle, locks.LOCK_EX | locks.LOCK_NB):
            if time.monotonic() >= give_up:
                raise Busy
            time.sleep(0.05)
        yield
    finally:
        os.close(handle)


def _scale(width, height):
    """How much smaller the public copy is; 1 for no change."""
    return min(1, max(MAX_SIDE / max(width, height), MIN_SHORT_SIDE / min(width, height)),
               (MAX_COPY_PIXELS / (width * height)) ** 0.5)


def _check_size(image):
    pixels = image.width * image.height
    if pixels > MAX_PIXELS.get(image.format, MAX_PIXELS_OTHER):
        raise TooLarge('too many pixels')
    if image.info.get('progressive') or image.info.get('progression'):
        # Two bytes for every value of every colour layer.
        layers = [across * down for _, across, down, _ in image.layer]
        if 2 * pixels * sum(layers) / max(layers) > MAX_PROGRESSIVE_BYTES:
            raise TooLarge('too many pixels for a progressive JPEG')


def _small_picture(source):
    """(picture, is it a photo, has it transparent parts). At most `_scale` of
    the upload; everything larger is freed when this returns."""
    with Image.open(source) as image:
        _check_size(image)
        photo = image.format in ('JPEG', 'MPO')
        size = image.size
        if photo:
            # Decode at the next larger size that the format offers.
            image.draft(None, [max(1, int(side * _scale(*size))) for side in size])
        image.load()
        if not photo:
            size = image.size  # loading a TIFF turns it upright
        transparent = not photo and (
            image.mode in ('LA', 'PA', 'RGBA') or 'transparency' in image.info)
        highest = None
        picture = image
        if image.mode.startswith(('I', 'F')):
            highest = max(image.getextrema()[1], 1)
            picture = image.convert('F')
        elif image.mode in ('1', 'P', 'PA') or 'transparency' in image.info:
            picture = image.convert('RGBA' if transparent else 'RGB')
        small = tuple(max(1, round(side * _scale(*size))) for side in size)
        if picture.size != small:
            picture = picture.resize(small, Image.Resampling.LANCZOS)
        if highest:
            # 16-bit scans: scale down instead of clipping to white.
            picture = picture.point(lambda v: v * (255 / highest)).convert('L')
        return picture, photo, transparent


def clean_copy(source):
    """(ContentFile, extension) holding the pixels of `source` and nothing else.

    The rotation is applied, a large picture is made smaller, an animation
    becomes its first picture, and a camera file with several pictures inside
    keeps only the first. Raises `Busy` when other images take too long.
    """
    with _one_at_a_time():
        try:
            source.seek(0)
            picture, photo, transparent = _small_picture(source)
            picture = _to_srgb(ImageOps.exif_transpose(picture))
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
            except (CannotClean, Busy) as error:
                raise ValidationError(error.advice) from error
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
