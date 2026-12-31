"""Where uploaded files live.

  PUBLIC_MEDIA_ROOT     world-readable, served by nginx itself at /public-media/
  MEDIA_ROOT            restricted files, only through MediaDownloadView
  SENSITIVE_MEDIA_ROOT  sensitive files, untouched originals and quarantine

The first folder of a stored name says which tree a file is in. New uploads
are written to a private tree; `cases.files` moves them to where the case and
the item allow.
"""

from __future__ import annotations

from urllib.parse import quote

from django.conf import settings
from django.core.files.storage import FileSystemStorage, Storage

PUBLIC_PREFIX = 'public/'
SENSITIVE_PREFIX = 'sensitive/'
PROTECTED_PREFIX = 'uploads/'
PROFILE_PREFIX = 'profiles/'


def public_media_storage():
    return FileSystemStorage(
        location=settings.PUBLIC_MEDIA_ROOT, base_url=settings.PUBLIC_MEDIA_URL)


def protected_media_storage():
    return FileSystemStorage(location=settings.MEDIA_ROOT, base_url=settings.MEDIA_URL)


def sensitive_media_storage():
    return FileSystemStorage(location=settings.SENSITIVE_MEDIA_ROOT)


class MediaStorageRouter(Storage):
    """Hands every call to the tree named by the first folder of the path."""

    def _select(self, name):
        """(storage, path inside it, prefix to put back)"""
        if name.startswith(PUBLIC_PREFIX):
            return public_media_storage(), name[len(PUBLIC_PREFIX):], PUBLIC_PREFIX
        if name.startswith(SENSITIVE_PREFIX):
            return sensitive_media_storage(), name[len(SENSITIVE_PREFIX):], SENSITIVE_PREFIX
        return protected_media_storage(), name, ''

    def _open(self, name, mode='rb'):
        storage, path, _ = self._select(name)
        return storage.open(path, mode)

    def save(self, name, content, max_length=None):
        storage, path, prefix = self._select(name or content.name)
        return prefix + storage.save(path, content, max_length=max_length)

    def delete(self, name):
        storage, path, _ = self._select(name)
        storage.delete(path)

    def exists(self, name):
        storage, path, _ = self._select(name)
        return storage.exists(path)

    def url(self, name):
        storage, path, prefix = self._select(name)
        if prefix == SENSITIVE_PREFIX:
            # The download view needs the full name.
            return settings.MEDIA_URL + quote(name)
        return storage.url(path)

    def path(self, name):
        storage, path, _ = self._select(name)
        return storage.path(path)

    def size(self, name):
        storage, path, _ = self._select(name)
        return storage.size(path)


class ProfileStorageRouter(MediaStorageRouter):
    """The same, for portraits: `profiles/...` is in the public tree."""

    def _select(self, name):
        if name.startswith(PROFILE_PREFIX):
            return public_media_storage(), name, ''
        return super()._select(name)


# Named by migrations, so these must stay importable.
def media_storage_router():
    return MediaStorageRouter()


def profile_storage_router():
    return ProfileStorageRouter()
