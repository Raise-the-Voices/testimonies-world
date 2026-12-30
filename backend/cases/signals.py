"""Keeps stored files in step with the rows, whoever changes them: the API,
the admin or a command. The rules are in `cases.files`."""

from pathlib import Path

from django.core.signals import request_finished, request_started
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from . import files
from .models import Media, Person, Report
from .storage import media_storage_router, profile_storage_router

_FIELDS = {
    Media: ('file', 'original_file', media_storage_router),
    Person: ('profile_image', 'profile_image_original', profile_storage_router),
}


@receiver(pre_save, sender=Media)
@receiver(pre_save, sender=Person)
@receiver(pre_save, sender=Report)
def notice_new_file(sender, instance, raw=False, update_fields=None, **kwargs):
    instance._replaced_files = ()
    instance._before = None
    if raw:
        return
    if instance.pk:
        instance._before = sender.objects.filter(pk=instance.pk).first()
    if sender is Report:
        return
    field, original_field, _ = _FIELDS[sender]
    if update_fields is not None and field not in update_fields:
        return
    file = getattr(instance, field)
    if sender is Media and file and not file._committed:
        # Stored names are random; keep the real one for the download.
        instance.original_name = Path(file.name).name[:255]
    old = instance._before and getattr(instance._before, field)
    if not old:
        return
    if (not file or file._committed) and (file.name or '') in (old.name, instance.loaded_file):
        # Nobody chose another file. The stored one may have moved since this
        # instance was read, for example by the save of its case.
        setattr(instance, field, old.name)
        setattr(instance, original_field, getattr(instance._before, original_field))
        return
    instance._replaced_files = (old.name, getattr(instance._before, original_field))
    setattr(instance, original_field, None)


@receiver(post_save, sender=Media)
@receiver(post_save, sender=Person)
@receiver(post_save, sender=Report)
def settle_files(sender, instance, raw=False, **kwargs):
    if raw:
        return
    files.settle_after_save(instance, instance._before)
    if sender is not Report:
        instance.remember_file()
        files.retire_after_commit(_FIELDS[sender][2](), instance._replaced_files)


@receiver(post_delete, sender=Media)
@receiver(post_delete, sender=Person)
def keep_deleted_files(sender, instance, **kwargs):
    field, original_field, storage = _FIELDS[sender]
    file = getattr(instance, field)
    files.retire_after_commit(
        storage(), [file.name if file else '', getattr(instance, original_field)])


@receiver(request_started)
def start_tracking_files(sender, **kwargs):
    files.begin_tracking()


@receiver(request_finished)
def drop_files_of_rolled_back_changes(sender, **kwargs):
    files.drop_unclaimed()
