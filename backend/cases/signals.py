"""Keeps stored files in step with the rows, whoever changes them: the API,
the admin or a command. The rules are in `cases.files`."""

from pathlib import Path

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
def notice_new_file(sender, instance, raw=False, update_fields=None, **kwargs):
    field, original_field, _ = _FIELDS[sender]
    instance._replaced_files = ()
    if raw or (update_fields is not None and field not in update_fields):
        return
    file = getattr(instance, field)
    if sender is Media and file and not file._committed:
        # Stored names are random; keep the real one for the download.
        instance.original_name = Path(file.name).name[:255]
    if not instance.pk:
        return
    old = sender.objects.filter(pk=instance.pk).values_list(field, original_field).first()
    if old and old[0] and (not file or not file._committed or file.name != old[0]):
        instance._replaced_files = old
        setattr(instance, original_field, None)


@receiver(post_save, sender=Media)
@receiver(post_save, sender=Person)
def settle_files(sender, instance, raw=False, **kwargs):
    if raw:
        return
    if sender is Media:
        files.settle_media(instance)
    else:
        files.settle_case(instance)
    files.retire_after_commit(_FIELDS[sender][2](), instance._replaced_files)


@receiver(post_save, sender=Report)
def settle_report_files(sender, instance, raw=False, **kwargs):
    if not raw:
        files.settle_all(files.with_file(report=instance))


@receiver(post_delete, sender=Media)
@receiver(post_delete, sender=Person)
def keep_deleted_files(sender, instance, **kwargs):
    field, original_field, storage = _FIELDS[sender]
    file = getattr(instance, field)
    files.retire_after_commit(
        storage(), [file.name if file else '', getattr(instance, original_field)])
