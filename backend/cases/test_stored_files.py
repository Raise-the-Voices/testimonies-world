"""Where files end up, what the public copy holds, and that nothing is lost."""

import io
import os
import stat
import subprocess
import sys
import tempfile
from io import StringIO
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import Group, Permission, User
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import transaction
from django.test import SimpleTestCase, override_settings
from PIL import Image
from rest_framework.test import APIClient

from cases import files, images
from cases.management.commands.repair_data import Command
from cases.models import AuditLog, FamilyRelationship, Media, Person, Report
from testimonies.test_base import BaseTestCase

DEVICE = b'Secret Camera'


def picture(form='JPEG', mode='RGB', size=(40, 20), rotated=False, **save):
    exif = Image.Exif()
    exif[0x010F] = DEVICE.decode()  # the maker of the camera
    exif.get_ifd(0x8825)[2] = (31.0, 12.0, 5.0)  # where it was taken
    if rotated:
        exif[0x0112] = 6
    out = io.BytesIO()
    if form in ('JPEG', 'PNG', 'WEBP', 'TIFF'):
        save['exif'] = exif
    Image.new(mode, size).save(out, form, **save)
    return out.getvalue()


def user(name, group=None, **kwargs):
    account = User.objects.create_user(name, password='x', **kwargs)
    if group:
        account.groups.add(Group.objects.get_or_create(name=group)[0])
    return account


class CleanCopyTests(SimpleTestCase):
    def clean(self, data):
        content, extension = images.clean_copy(io.BytesIO(data))
        return Image.open(io.BytesIO(content.read())), extension

    def test_hidden_data_is_gone_and_the_rotation_applied(self):
        data = picture(rotated=True)
        self.assertIn(DEVICE, data)
        result, extension = self.clean(data)
        self.assertEqual((extension, result.size), ('jpg', (20, 40)))
        self.assertFalse(result.getexif())
        self.assertFalse(result.getexif().get_ifd(0x8825))

    def test_every_kind_of_picture(self):
        frames = [Image.new('RGB', (9, 9), c) for c in ('red', 'blue')]

        def several(form):
            out = io.BytesIO()
            frames[0].save(out, form, save_all=True, append_images=frames[1:])
            return out.getvalue()

        for name, data, mode in (
            ('cmyk', picture(mode='CMYK'), 'RGB'), ('grey', picture(mode='L'), 'RGB'),
            ('palette', picture('PNG', 'P'), 'RGB'), ('alpha', picture('PNG', 'RGBA'), 'RGBA'),
            ('16 bit', picture('PNG', 'I;16'), 'RGB'), ('one bit', picture('PNG', '1'), 'RGB'),
            ('gif', several('GIF'), 'RGB'), ('phone', several('MPO'), 'RGB'),
            ('webp', picture('WEBP'), 'RGB'), ('tiff', picture('TIFF'), 'RGB'),
        ):
            with self.subTest(name):
                result, _ = self.clean(data)
                self.assertEqual(result.mode, mode)
                self.assertEqual(getattr(result, 'n_frames', 1), 1)
                self.assertFalse(result.getexif())

    def test_what_cannot_be_cleaned_is_refused(self):
        big = io.BytesIO()
        Image.new('1', (10000, 6000)).save(big, 'PNG')
        for data in (b'not a picture', picture()[:200], big.getvalue()):
            with self.assertRaises(images.CannotClean):
                images.clean_copy(io.BytesIO(data))


class LargePictureTests(SimpleTestCase):
    """Phones send 48 megapixels; the server has little memory."""

    def clean(self, data):
        content, _ = images.clean_copy(io.BytesIO(data))
        return Image.open(io.BytesIO(content.read()))

    def test_the_public_copy_has_a_sensible_size(self):
        for size, expected in (((4032, 3024), (1920, 2560)), ((2560, 100), (100, 2560)),
                               ((900, 7000), (7000, 900)), ((9000, 1080), (916, 7638))):
            result = self.clean(picture(size=size, rotated=True))
            for side, wanted in zip(result.size, expected):
                self.assertAlmostEqual(side, wanted, delta=80)
        self.assertEqual(self.clean(picture('PNG', 'RGBA', (3000, 2000))).size, (2560, 1707))
        self.assertEqual(self.clean(picture('PNG', 'I;16', (3000, 2000))).size, (2560, 1707))

    def test_colours_and_corners_stay_where_they_are(self):
        image = Image.new('RGB', (6000, 4000), 'blue')
        image.paste('red', (0, 0, 3000, 2000))
        exif = Image.Exif()
        exif[0x0112] = 6
        for form in ('JPEG', 'PNG'):
            out = io.BytesIO()
            image.save(out, form, exif=exif)
            result = self.clean(out.getvalue())
            self.assertEqual(result.size, (1707, 2560))
            for place, colour in (((1650, 50), (255, 0, 0)), ((50, 50), (0, 0, 255)),
                                  ((1650, 2500), (0, 0, 255))):
                for got, wanted in zip(result.getpixel(place), colour):
                    self.assertAlmostEqual(got, wanted, delta=4)
        clear = Image.new('RGBA', (3000, 3000), (255, 0, 0, 0))
        clear.paste((0, 255, 0, 255), (0, 0, 1500, 3000))
        out = io.BytesIO()
        clear.save(out, 'PNG')
        result = self.clean(out.getvalue())
        self.assertEqual(result.getpixel((10, 10)), (0, 255, 0, 255))
        self.assertEqual(result.getpixel((2000, 10))[3], 0)

    def test_the_limit_depends_on_the_format(self):
        """A size is refused before anything is decoded."""
        def refused(form, size, **save):
            data = picture(form, 'L', size, **save)
            with mock.patch('PIL.ImageFile.ImageFile.load', side_effect=MemoryError):
                with self.assertRaises(images.CannotClean) as caught:
                    images.clean_copy(io.BytesIO(data))
            return isinstance(caught.exception, images.TooLarge)

        self.assertFalse(refused('JPEG', (12000, 9000)))
        self.assertTrue(refused('JPEG', (12100, 10000)))
        self.assertFalse(refused('PNG', (5000, 5000)))
        self.assertTrue(refused('PNG', (5010, 5000)))
        self.assertTrue(refused('WEBP', (4000, 3200)))
        self.assertFalse(refused('JPEG', (8000, 6000), progressive=True))
        self.assertTrue(refused('JPEG', (12000, 9000), progressive=True))

    def test_memory_for_a_phone_photo(self):
        """Measured in its own process, so nothing else is counted."""
        code = (
            'import io, resource, sys\n'
            'from django.conf import settings\n'
            'settings.configure(SENSITIVE_MEDIA_ROOT=sys.argv[1])\n'
            'from cases import images\n'
            'peak = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024\n'
            'before = peak()\n'
            'images.clean_copy(open(sys.argv[2], "rb"))\n'
            'print(peak() - before)\n')
        with tempfile.TemporaryDirectory() as folder:
            photo = Path(folder, 'photo.jpg')
            photo.write_bytes(picture(size=(8064, 6048), rotated=True))
            result = subprocess.run(
                [sys.executable, '-c', code, folder, str(photo)],
                capture_output=True, text=True, timeout=60, cwd=settings.BASE_DIR)
        self.assertLess(int(result.stdout or 9999), 200, result.stderr)


class FileTestCase(BaseTestCase):
    """Every test has its own empty folders."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        overrides = override_settings(
            MEDIA_ROOT=self.root / 'media', SENSITIVE_MEDIA_ROOT=self.root / 'sensitive_media',
            PUBLIC_MEDIA_ROOT=self.root / 'public_media')
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.client = APIClient()
        self.volunteer = user('vol', 'Volunteer')
        self.advocate = user('adv', 'Advocate')
        self.staff = user('boss', is_staff=True, is_superuser=True)
        self.person = Person.objects.create(name='A B', country='C', is_published=True)

    def on_disk(self, tree):
        base = self.root / tree
        return sorted(p.relative_to(base).as_posix() for p in base.rglob('*') if p.is_file())

    def run_command(self, name, *args):
        out = StringIO()
        with self.captureOnCommitCallbacks(execute=True):
            call_command(name, *args, stdout=out, stderr=out)
        return out.getvalue()

    def public_bytes(self):
        return b''.join(
            (self.root / 'public_media' / name).read_bytes() for name in self.on_disk('public_media'))

    def upload(self, name='IMG_Ali_Hassan.jpg', data=None, who=None, **values):
        self.client.force_login(who or self.volunteer)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post('/api/media/', {
                'person': self.person.pk, 'media_type': 'photo', 'visibility': 'public',
                'file': SimpleUploadedFile(name, data or picture()), **values})
        self.assertEqual(response.status_code, 201, response.content)
        return Media.objects.get(pk=response.json()['id'])

    def change(self, row, **values):
        """Like an edit in the API or the admin."""
        with self.captureOnCommitCallbacks(execute=True):
            for name, value in values.items():
                setattr(row, name, value)
            row.save()
        for media in Media.objects.all():
            if media.file:
                self.assertTrue(media.file.storage.exists(media.file.name))
            if media.original_file:
                self.assertTrue(media.file.storage.exists(media.original_file))


class PublicFolderTests(FileTestCase):
    def test_a_public_photo_is_a_clean_copy_with_a_random_name(self):
        media = self.upload()
        self.assertEqual(len(self.on_disk('public_media')), 1)
        self.assertNotIn(DEVICE, self.public_bytes())
        self.assertRegex(media.file.name, r'^public/clean-[0-9a-f]{32}\.jpg$')
        self.assertEqual(media.original_name, 'IMG_Ali_Hassan.jpg')
        with media.file.storage.open(media.original_file) as original:
            self.assertEqual(original.read(), picture())
        self.assertEqual(self.on_disk('media'), [])  # no stray copy

    def test_default_is_restricted(self):
        self.client.force_login(self.volunteer)
        response = self.client.post('/api/media/', {
            'person': self.person.pk, 'file': SimpleUploadedFile('a.jpg', picture())})
        self.assertEqual(response.json()['visibility'], 'restricted')
        self.assertEqual(self.on_disk('public_media'), [])

    def test_the_file_follows_the_visibility(self):
        media = self.upload()
        for visibility, tree in (('restricted', 'media'), ('sensitive', 'sensitive_media'),
                                 ('public', 'public_media'), ('sensitive', 'sensitive_media')):
            self.change(media, visibility=visibility)
            media.refresh_from_db()
            files_there = {t: self.on_disk(t) for t in ('media', 'public_media', 'sensitive_media')}
            self.assertEqual(bool(files_there['public_media']), visibility == 'public')
            self.assertTrue(Path(media.file.path).is_relative_to(self.root / tree))
            if visibility != 'public':
                self.assertEqual(Path(media.file.path).read_bytes(), picture())

    def test_the_file_follows_the_case_and_the_report(self):
        report = Report.objects.create(person=self.person, narrative='n')
        self.upload(report=report.pk)
        with self.captureOnCommitCallbacks(execute=True):
            self.person.profile_image.save('me.jpg', ContentFile(picture()))
        self.assertEqual(len(self.on_disk('public_media')), 2)
        self.assertNotIn(DEVICE, self.public_bytes())
        for row, values, left in (
            (self.person, {'is_published': False}, 0),
            (self.person, {'is_published': True}, 2),
            (self.person, {'consent_public_publication': 'no'}, 0),
            (self.person, {'consent_public_publication': 'yes'}, 2),
            (self.person, {'photograph_public': 'no'}, 0),
            (self.person, {'photograph_public': ''}, 2),
            (self.person, {'public_identity_level': 'anonymous'}, 0),
            (self.person, {'public_identity_level': 'full'}, 2),
            (report, {'is_private': True}, 1),
            (report, {'is_private': False}, 2),
            (report, {'qc_review_decision': 'internal_only'}, 1),
        ):
            row.refresh_from_db()
            self.change(row, **values)
            self.assertEqual(len(self.on_disk('public_media')), left, values)
        for name in self.on_disk('sensitive_media'):
            self.assertFalse(name.startswith('quarantine/') and
                             (self.root / 'sensitive_media' / name).read_bytes() == b'')

    def test_public_item_of_a_draft_waits_in_the_private_folder(self):
        self.change(self.person, is_published=False)
        media = self.upload()
        self.assertEqual(self.on_disk('public_media'), [])
        self.client.force_login(self.volunteer)
        self.assertEqual(self.client.get(media.file.url).status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get('/api/media/').json()['count'], 0)
        self.assertEqual(self.client.get(media.file.url).status_code, 401)
        self.client.force_login(user('nobody'))
        self.assertEqual(self.client.get(media.file.url).status_code, 403)

    def test_a_picture_that_cannot_be_cleaned_stays_inside(self):
        self.client.force_login(self.volunteer)
        broken = {'person': self.person.pk, 'media_type': 'photo'}
        for visibility, status in (('public', 400), ('restricted', 201)):
            response = self.client.post('/api/media/', {
                **broken, 'visibility': visibility, 'file': SimpleUploadedFile('a.heic', b'heic')})
            self.assertEqual(response.status_code, status, response.content)
        media = Media.objects.get()
        response = self.client.patch(f'/api/media/{media.pk}/', {'visibility': 'public'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('visibility', response.json())
        # Any other way in: it is taken back to restricted.
        self.change(media, visibility='public')
        media.refresh_from_db()
        self.assertEqual(media.visibility, 'restricted')
        self.assertEqual(self.on_disk('public_media'), [])

    def test_a_photo_named_pdf_is_refused(self):
        self.client.force_login(self.volunteer)
        response = self.client.post('/api/media/', {
            'person': self.person.pk, 'file': SimpleUploadedFile('a.pdf', picture())})
        self.assertEqual(response.status_code, 400)

    def test_publishing_fails_loudly_and_loses_nothing(self):
        media = self.upload(visibility='restricted')
        for broken in ('cases.files._store', 'cases.files._copy'):
            with mock.patch(broken, side_effect=OSError('disk full')):
                with self.assertRaises(OSError), transaction.atomic():
                    self.change(media, visibility='public')
            row = Media.objects.get(pk=media.pk)
            self.assertEqual(row.visibility, 'restricted')
            self.assertEqual(Path(row.file.path).read_bytes(), picture())
            self.assertEqual(self.on_disk('public_media'), [])
            media = row

    def test_a_change_that_is_rolled_back_leaves_no_public_file(self):
        media = self.upload(visibility='restricted')
        files.begin_tracking()
        with self.assertRaises(RuntimeError), transaction.atomic():
            # No commit callbacks: a rolled back change never runs them.
            media.visibility = 'public'
            media.save()
            self.assertEqual(len(self.on_disk('public_media')), 1)
            raise RuntimeError('a later step failed')
        files.drop_unclaimed()
        row = Media.objects.get(pk=media.pk)
        self.assertEqual(row.visibility, 'restricted')
        self.assertEqual(self.on_disk('public_media'), [])
        self.assertEqual(self.on_disk('sensitive_media'), [])
        self.assertEqual(Path(row.file.path).read_bytes(), picture())

    def test_a_change_that_is_kept_keeps_its_public_file(self):
        media = self.upload(visibility='restricted')
        files.begin_tracking()
        self.change(media, visibility='public')
        files.drop_unclaimed()
        row = Media.objects.get(pk=media.pk)
        self.assertEqual(self.on_disk('public_media'), [row.file.name.removeprefix('public/')])
        self.assertTrue(row.file.storage.exists(row.original_file))

    def test_every_request_starts_and_ends_the_tracking(self):
        from django.core.signals import request_finished, request_started
        from cases import signals
        for signal, receiver in ((request_started, signals.start_tracking_files),
                                 (request_finished, signals.drop_files_of_rolled_back_changes)):
            self.assertTrue(signal.disconnect(receiver), receiver)
            signal.connect(receiver)

    def test_two_rows_with_one_file(self):
        first = self.upload()
        second = Media.objects.create(person=self.person, file=first.file.name,
                                      original_file=first.original_file, visibility='public')
        self.change(first, visibility='restricted')
        second.refresh_from_db()
        self.assertTrue(second.file.storage.exists(second.file.name))


class BusyTests(FileTestCase):
    """One picture at a time, whichever process works on it."""

    def setUp(self):
        super().setUp()
        patch = mock.patch('cases.images.LOCK_SECONDS', 0.2)
        patch.start()
        self.addCleanup(patch.stop)

    def other_process(self):
        """Holds the lock until it is killed, like a server that crashes."""
        folder = self.root / 'sensitive_media'
        folder.mkdir(parents=True, exist_ok=True)
        process = subprocess.Popen(
            [sys.executable, '-c',
             'import sys, time\n'
             'from django.conf import settings\n'
             'settings.configure(SENSITIVE_MEDIA_ROOT=sys.argv[1])\n'
             'from cases import images\n'
             'with images._one_at_a_time():\n'
             '    print("held", flush=True)\n'
             '    time.sleep(60)\n', str(folder)],
            stdout=subprocess.PIPE, cwd=settings.BASE_DIR)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline(), b'held\n')
        return process

    def test_wait_give_up_and_go_on(self):
        process = self.other_process()
        with self.assertRaises(images.Busy):
            images.clean_copy(io.BytesIO(picture()))
        process.kill()
        images.clean_copy(io.BytesIO(picture()))
        with self.assertRaises(images.CannotClean):
            images.clean_copy(io.BytesIO(b'broken'))
        images.clean_copy(io.BytesIO(picture()))  # free again after a failure

    def test_answers_while_busy(self):
        self.change(self.person, is_published=False)
        self.upload()
        self.client.force_login(self.staff)
        self.other_process()
        response = self.client.post('/api/media/', {
            'person': self.person.pk, 'media_type': 'photo', 'visibility': 'public',
            'file': SimpleUploadedFile('a.jpg', picture())})
        self.assertEqual((response.status_code, response.json()), (400, {'file': [images.BUSY]}))
        # Publishing prepares the photos of the case: all of it or nothing.
        url = f'/api/persons/{self.person.pk}/'
        response = self.client.patch(url, {'is_published': True}, format='json')
        self.assertEqual((response.status_code, response.json()), (409, {'detail': images.BUSY}))
        self.person.refresh_from_db()
        self.assertFalse(self.person.is_published)
        self.assertEqual(self.on_disk('public_media'), [])

    def test_an_item_is_not_restricted_because_the_server_was_busy(self):
        self.change(self.person, is_published=False)
        media = self.upload()
        process = self.other_process()
        self.client.force_login(self.staff)
        url = f'/api/persons/{self.person.pk}/'
        self.assertEqual(
            self.client.patch(url, {'is_published': True}, format='json').status_code, 409)
        media.refresh_from_db()
        self.assertEqual(media.visibility, 'public')
        process.kill()
        process.wait()
        self.assertEqual(
            self.client.patch(url, {'is_published': True}, format='json').status_code, 200)
        self.assertEqual(len(self.on_disk('public_media')), 1)

    def test_repair_goes_on_and_can_be_repeated(self):
        path = self.root / 'public_media' / 'old.jpg'
        path.parent.mkdir(parents=True)
        path.write_bytes(picture())
        media = Media.objects.create(person=self.person, media_type='photo')
        Media.objects.filter(pk=media.pk).update(file='public/old.jpg', visibility='public')
        process = self.other_process()
        out = StringIO()
        call_command('repair_data', stdout=out, stderr=out)
        self.assertIn('not checked', out.getvalue())
        call_command('repair_data', '--apply', stdout=out, stderr=out)
        self.assertIn('Failed: 1', out.getvalue())
        process.kill()
        out = StringIO()
        call_command('repair_data', '--apply', stdout=out, stderr=out)
        self.assertIn('Failed: 0', out.getvalue())
        media.refresh_from_db()
        self.assertEqual(media.visibility, 'public')


class EvidenceTests(FileTestCase):
    """What was uploaded stays."""

    def test_a_stored_file_cannot_be_replaced(self):
        media = self.upload()
        self.client.force_login(self.staff)
        for value in (SimpleUploadedFile('b.jpg', picture(size=(5, 5))), ''):
            response = self.client.patch(f'/api/media/{media.pk}/', {'file': value})
            self.assertEqual(response.status_code, 400)
            self.assertIn('file', response.json())
        response = self.client.patch(f'/api/media/{media.pk}/', {'description': 'd'})
        self.assertEqual(response.status_code, 200)

        url = f'/admin/cases/media/{media.pk}/change/'
        form = {'person': self.person.pk, 'media_type': 'photo', 'visibility': 'public',
                'description': 'new'}
        for extra in ({'file-clear': 'on'}, {'file': SimpleUploadedFile('b.jpg', picture())}):
            self.client.post(url, {**form, **extra}, format='multipart')
            fresh = Media.objects.get(pk=media.pk)
            self.assertEqual(fresh.file.name, media.file.name)

    def test_deleting_keeps_the_files_in_quarantine_and_names_them(self):
        report = Report.objects.create(person=self.person, narrative='n', is_private=True)
        media = self.upload(report=report.pk, visibility='sensitive', who=self.advocate)
        self.upload()
        self.client.force_login(self.staff)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(f'/api/persons/{self.person.pk}/')
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.on_disk('public_media'), [])
        kept = self.on_disk('sensitive_media')
        self.assertEqual(len(kept), 2)  # both uploads, not the public copy
        self.assertEqual({(self.root / 'sensitive_media' / n).read_bytes() for n in kept},
                         {picture()})
        self.assertTrue(all(name.startswith('quarantine/') for name in kept))
        details = AuditLog.objects.get(action='deleted', target_type='person').details
        self.assertIn(f'reports=1 [{report.pk}]', details)
        self.assertIn('media=2', details)
        self.assertIn(media.file.name, details)

    def test_a_replaced_portrait_is_kept(self):
        url = f'/api/persons/{self.person.pk}/'
        self.client.force_login(self.volunteer)
        for size in ((10, 10), (20, 20)):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.patch(
                    url, {'profile_image': SimpleUploadedFile('me.jpg', picture(size=size))})
            self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(len(self.on_disk('public_media')), 1)
        kept = [(self.root / 'sensitive_media' / n).read_bytes()
                for n in self.on_disk('sensitive_media')]
        self.assertIn(picture(size=(10, 10)), kept)
        self.assertIn(picture(size=(20, 20)), kept)

    def test_who_may_delete_an_item(self):
        media, other = self.upload(), self.upload(who=self.staff)
        self.client.force_login(self.volunteer)
        self.assertEqual(self.client.delete(f'/api/media/{other.pk}/').status_code, 403)
        self.assertEqual(self.client.delete(f'/api/media/{media.pk}/').status_code, 204)
        self.client.force_login(self.advocate)
        self.assertEqual(self.client.delete(f'/api/media/{other.pk}/').status_code, 204)


def broken_disk(*args, **kwargs):
    """No links between folders (EXDEV) and no room for a copy."""
    return mock.patch.multiple(
        'cases.files', os=mock.Mock(wraps=os, link=mock.Mock(side_effect=OSError(18, 'EXDEV'))),
        shutil=mock.Mock(copyfile=mock.Mock(side_effect=OSError(28, 'No space left'))))


class FullDiskTests(FileTestCase):
    """The answer of a family is saved whatever happens to the files."""

    def setUp(self):
        super().setUp()
        self.document = self.upload('a.pdf', b'%PDF-1.4 x', media_type='document')
        self.photo = self.upload()
        self.client.patch(f'/api/persons/{self.person.pk}/',
                          {'profile_image': SimpleUploadedFile('me.jpg', picture())})
        self.names = self.on_disk('public_media')

    def refuse(self, **values):
        self.client.force_login(self.advocate)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(f'/api/persons/{self.person.pk}/', values)
        self.assertEqual(response.status_code, 200, response.content)

    def assert_nothing_is_served(self):
        left = self.on_disk('public_media')
        self.assertFalse(set(left) & set(self.names))
        for name in left:
            self.assertIn('hidden-', name)
            mode = (self.root / 'public_media' / name).stat().st_mode
            self.assertEqual(stat.S_IMODE(mode), 0)

    def test_a_refusal_with_a_full_disk(self):
        with broken_disk(), self.assertLogs('cases.files', 'ERROR'):
            self.refuse(consent_public_publication='no')
        self.person.refresh_from_db()
        self.assertEqual(self.person.consent_public_publication, 'no')
        self.assert_nothing_is_served()
        self.document.refresh_from_db()
        self.assertTrue(self.document.file.storage.exists(self.document.file.name))

        with broken_disk():
            out = self.run_command('repair_data', '--apply')
        self.assertIn('Changed: 0. Failed: 3', out)

        out = self.run_command('repair_data', '--apply')
        self.assertIn('Failed: 0', out)
        self.assertEqual(self.on_disk('public_media'), [])
        self.document.refresh_from_db()
        self.assertEqual(Path(self.document.file.path).read_bytes(), b'%PDF-1.4 x')
        self.photo.refresh_from_db()
        self.assertEqual(Path(self.photo.file.path).read_bytes(), picture())
        self.assertIn('Changed: 0. Failed: 0', self.run_command('repair_data', '--apply'))

    def test_private_files_without_a_case_are_listed_and_kept(self):
        self.refuse(is_published='false')
        self.document.refresh_from_db()
        used = Path(self.document.file.path)
        left = used.with_name('left-over.jpg')
        left.write_bytes(b'x')
        out = self.run_command('repair_data', '--apply')
        self.assertIn(str(left), out)
        self.assertNotIn(str(used), out)
        self.assertTrue(left.exists())

    def test_every_way_to_close_an_item(self):
        with broken_disk():
            self.refuse(is_published='false')
        self.assert_nothing_is_served()
        self.refuse(is_published='true')  # and back, with a working disk
        self.assertEqual(len(self.on_disk('public_media')), 3)
        self.assertNotIn('hidden-', ''.join(self.on_disk('public_media')))
        self.names = self.on_disk('public_media')
        self.document.refresh_from_db()
        with broken_disk():
            self.change(self.document, visibility='sensitive')
        self.assertEqual(Media.objects.get(pk=self.document.pk).visibility, 'sensitive')
        self.assertEqual(len(self.on_disk('public_media')), 3)
        hidden = [n for n in self.on_disk('public_media') if 'hidden-' in n]
        self.assertEqual(len(hidden), 1)

    def test_a_file_that_cannot_even_be_hidden(self):
        with mock.patch('cases.files._shut', side_effect=OSError('read only')), \
                broken_disk():
            self.refuse(consent_public_publication='no')
        self.person.refresh_from_db()
        self.assertEqual(self.person.consent_public_publication, 'no')

    def test_separate_mounts_with_room(self):
        with mock.patch('cases.files.os.link', side_effect=OSError(18, 'EXDEV')):
            self.refuse(consent_public_publication='no')
        self.assertEqual(self.on_disk('public_media'), [])
        self.document.refresh_from_db()
        self.assertEqual(Path(self.document.file.path).read_bytes(), b'%PDF-1.4 x')

    def test_an_old_photo_that_is_not_clean_does_not_stop_a_refusal(self):
        """The refusal of the photo of one item, while another still waits for
        its clean copy."""
        (self.root / 'public_media' / 'old.jpg').write_bytes(picture())
        Media.objects.bulk_create([Media(person=self.person, media_type='document',
                                         visibility='public', file='public/old.jpg')])
        with mock.patch('cases.images.clean_copy', side_effect=images.Busy('busy')):
            self.refuse(photograph_public='no')
        self.person.refresh_from_db()
        self.assertEqual(self.person.photograph_public, 'no')

    def test_a_locked_file_is_not_an_error_page(self):
        media = self.upload(visibility='restricted')
        with mock.patch('django.core.files.storage.FileSystemStorage.open',
                        side_effect=PermissionError('locked')):
            self.assertEqual(self.client.get(media.file.url).status_code, 404)

    def test_one_failing_clean_up_does_not_stop_the_next(self):
        ran = []
        with mock.patch('cases.files._retire', side_effect=[OSError('x'), None]) as retire, \
                self.captureOnCommitCallbacks(execute=True):
            files.retire_after_commit(None, ['a'])
            files.retire_after_commit(None, ['b'])
            transaction.on_commit(lambda: ran.append(1))
        self.assertEqual((retire.call_count, ran), (2, [1]))


class StaleRowTests(FileTestCase):
    """Code that saves a row it read before the file moved."""

    def test_a_case_and_its_items_in_one_admin_form(self):
        media = self.upload()
        self.client.force_login(self.staff)
        url = f'/admin/cases/person/{self.person.pk}/change/'
        page = self.client.get(url)
        form = {}
        for part in [page.context['adminform'].form] + [
                f for s in page.context['inline_admin_formsets']
                for f in [s.formset.management_form, *s.formset.initial_forms]]:
            for field in part:
                value = field.value()
                if value is not None and value is not False and field.name not in (
                        'file', 'profile_image'):
                    form[field.html_name] = value
        form['consent_public_publication'] = 'no'
        items = next(s.formset for s in page.context['inline_admin_formsets']
                     if s.formset.model is Media)
        form[f'{items.prefix}-0-description'] = 'changed too'
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(url, form)
        self.assertEqual(response.status_code, 302)
        row = Media.objects.get(pk=media.pk)
        self.assertEqual(row.description, 'changed too')
        self.assertTrue(row.file.name.startswith('uploads/'))
        self.assertEqual(Path(row.file.path).read_bytes(), picture())
        self.assertEqual(self.on_disk('public_media'), [])
        self.assertEqual(self.on_disk('sensitive_media'), [])

    def test_any_stale_instance(self):
        media = self.upload()
        self.change(self.person, profile_image=SimpleUploadedFile('me.jpg', picture()))
        stale, person = Media.objects.get(pk=media.pk), Person.objects.get(pk=self.person.pk)
        self.change(Person.objects.get(pk=self.person.pk), photograph_public='no')
        self.change(stale, description='x')
        self.change(person, occupation='y', photograph_public='no')
        for row in (Media.objects.get(pk=media.pk).file,
                    Person.objects.get(pk=self.person.pk).profile_image):
            self.assertTrue(row.name.startswith('uploads/'), row.name)
            self.assertEqual(Path(row.path).read_bytes(), picture())
        self.assertFalse(any('quarantine' in n for n in self.on_disk('sensitive_media')))
        self.change(person, photograph_public='')
        self.change(person, occupation='z')  # the same instance again
        fresh = Person.objects.get(pk=self.person.pk)
        self.assertTrue(fresh.profile_image.name.startswith('profiles/clean-'))
        self.assertTrue(fresh.profile_image_original)

    def test_removing_a_portrait_still_works(self):
        self.change(self.person, profile_image=SimpleUploadedFile('me.jpg', picture()))
        self.change(self.person, profile_image='')
        self.assertFalse(Person.objects.get(pk=self.person.pk).profile_image)
        self.assertEqual(self.on_disk('public_media'), [])
        self.assertEqual(len(self.on_disk('sensitive_media')), 1)


class ReturnToAnOlderVersionTests(FileTestCase):
    """The older version changes the file and leaves the original of before."""

    def test_the_new_photo_is_cleaned_and_the_old_original_is_kept(self):
        new = picture(size=(30, 30))
        media = self.upload()
        self.change(self.person, profile_image=SimpleUploadedFile('me.jpg', picture()))
        for name in ('public/IMG_1.jpg', 'profiles/IMG_2.jpg'):
            path = self.root / 'public_media' / name.removeprefix('public/')
            path.write_bytes(new)
        Media.objects.filter(pk=media.pk).update(file='public/IMG_1.jpg')
        Person.objects.filter(pk=self.person.pk).update(profile_image='profiles/IMG_2.jpg')
        out = self.run_command('repair_data', '--apply')
        self.assertIn('Failed: 0', out)
        self.assertNotIn(DEVICE, b''.join(
            (self.root / 'public_media' / row).read_bytes() for row in (
                Media.objects.get(pk=media.pk).file.name.removeprefix('public/'),
                Person.objects.get(pk=self.person.pk).profile_image.name)))
        storage = media.file.storage
        for original in (Media.objects.get(pk=media.pk).original_file,
                         Person.objects.get(pk=self.person.pk).profile_image_original):
            with storage.open(original) as file:
                self.assertEqual(file.read(), new)
        kept = [(self.root / 'sensitive_media' / n).read_bytes()
                for n in self.on_disk('sensitive_media') if n.startswith('quarantine/')]
        self.assertEqual(kept.count(picture()), 2)

    def test_going_private_uses_the_new_photo(self):
        new = picture(size=(30, 30))
        media = self.upload()
        (self.root / 'public_media' / 'IMG_1.jpg').write_bytes(new)
        Media.objects.filter(pk=media.pk).update(file='public/IMG_1.jpg')
        self.change(Media.objects.get(pk=media.pk), visibility='restricted')
        self.assertEqual(Path(Media.objects.get(pk=media.pk).file.path).read_bytes(), new)


class DownloadTests(FileTestCase):
    def test_sensitive_file_by_the_address_the_api_gives(self):
        media = self.upload(visibility='sensitive', who=self.advocate)
        address = self.client.get(f'/api/media/{media.pk}/').json()['file']
        response = self.client.get(address)
        self.assertEqual(response.status_code, 200)
        self.assertIn('IMG_Ali_Hassan.jpg', response['Content-Disposition'])
        self.assertEqual(response['Cache-Control'], 'no-store')
        self.assertTrue(AuditLog.objects.filter(
            target_id=media.pk, details='sensitive file download').exists())
        self.client.force_login(self.volunteer)
        self.assertEqual(self.client.get(address).status_code, 403)

    def test_same_file_name_twice_and_unknown_names(self):
        first = self.upload(visibility='restricted')
        second = self.upload(visibility='restricted')
        for media in (first, second):
            self.assertEqual(self.client.get(media.file.url).status_code, 200)
        for name in ('uploads/none.jpg', 'uploads/', '', 'uploads/../../settings.py',
                     'IMG_Ali_Hassan.jpg', 'sensitive/originals/x.jpg'):
            self.assertEqual(self.client.get(f'/media/{name}').status_code, 404, name)

    def test_originals_are_for_advocates(self):
        media = self.upload()
        with self.captureOnCommitCallbacks(execute=True):
            self.person.profile_image.save('me.jpg', ContentFile(picture()))
        person_url, media_url = f'/api/persons/{self.person.pk}/', f'/api/media/{media.pk}/'
        self.client.force_login(self.advocate)
        for address in (self.client.get(media_url).json()['original_url'],
                        self.client.get(person_url).json()['profile_image_original_url']):
            response = self.client.get(address)
            self.assertEqual(b''.join(response.streaming_content), picture())
        self.assertEqual(AuditLog.objects.filter(action='downloaded').count(), 2)
        self.client.force_login(self.volunteer)
        self.assertNotIn('original_url', self.client.get(media_url).json())
        self.assertNotIn('profile_image_original_url', self.client.get(person_url).json())
        self.assertEqual(self.client.get(f'{media_url}original/').status_code, 403)
        self.assertEqual(self.client.get(f'{person_url}photo-original/').status_code, 403)
        self.client.logout()
        public = self.client.get(media_url).json()
        self.assertFalse({'original_url', 'original_name', 'uploaded_by'} & set(public))
        self.assertIn(self.client.get(f'{media_url}original/').status_code, (401, 403))


class AdminTests(FileTestCase):
    """Django admin: the same tiers and the same audit trail."""

    def setUp(self):
        super().setUp()
        self.clerk = user('clerk', 'Volunteer', is_staff=True)
        self.clerk.user_permissions.set(Permission.objects.filter(
            content_type__app_label='cases', codename__regex='^(view|change|delete)_(person|report|media)$'))
        self.sensitive = Media.objects.create(
            person=self.person, visibility='sensitive', description='TOPSECRET', url='https://a.example/')
        self.report = Report.objects.create(
            person=self.person, narrative='n', internal_notes='INNERNOTE')

    def test_volunteer_staff_find_their_tier_only(self):
        self.client.force_login(self.clerk)
        item = f'/admin/cases/media/{self.sensitive.pk}/change/'
        self.assertEqual(self.client.get(item).status_code, 302)
        self.assertNotContains(self.client.get(
            f'/admin/cases/person/{self.person.pk}/change/'), 'TOPSECRET')
        self.assertNotContains(self.client.get(
            f'/admin/cases/report/{self.report.pk}/change/'), 'INNERNOTE')
        self.assertNotContains(self.client.get(
            f'/admin/cases/person/{self.person.pk}/change/'), 'name="is_published"')
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(item).status_code, 200)
        self.assertContains(self.client.get(
            f'/admin/cases/report/{self.report.pk}/change/'), 'INNERNOTE')

    def test_reading_and_changing_is_logged(self):
        self.client.force_login(self.staff)
        self.client.get('/admin/cases/person/')
        self.client.get(f'/admin/cases/person/{self.person.pk}/change/')
        self.client.post(f'/admin/cases/person/{self.person.pk}/delete/', {'post': 'yes'})
        rows = AuditLog.objects.order_by('pk').values_list('action', 'target_id', 'details')
        self.assertEqual(rows[0], ('viewed', 0, f'admin list: {self.person.pk}'))
        self.assertEqual(rows[1], ('viewed', self.person.pk, 'admin'))
        self.assertEqual(rows[2][:2], ('deleted', self.person.pk))
        self.assertIn('reports=1', rows[2][2])


class CommandTests(FileTestCase):
    def old_file(self, tree, name, data):
        path = self.root / tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def state(self):
        rows = [list(model.objects.order_by('pk').values()) for model in (Person, Media, Report)]
        return rows, [(t, self.on_disk(t)) for t in ('media', 'public_media', 'sensitive_media')]

    def person_with(self, portrait, **values):
        person = Person.objects.create(name='P Q', country='C', is_published=True)
        Person.objects.filter(pk=person.pk).update(profile_image=portrait, **values)
        return person

    def test_portraits_of_the_old_private_folder(self):
        shown = self.person_with('profiles/shown.jpg')
        refused = self.person_with('profiles/refused.jpg', photograph_public='no')
        draft = self.person_with('profiles/draft.jpg', is_published=False)
        broken = self.person_with('profiles/broken.jpg')
        self.person_with('profiles/lost.jpg')
        for name in ('shown', 'refused', 'draft', 'nobody'):
            self.old_file('media', f'profiles/{name}.jpg', picture())
        self.old_file('media', 'profiles/broken.jpg', b'broken')

        before = self.state()
        self.run_command('repair_data')
        self.assertEqual(self.state(), before)

        out = self.run_command('repair_data', '--apply')
        public = self.on_disk('public_media')
        self.assertEqual(len(public), 1)
        self.assertNotIn(DEVICE, self.public_bytes())
        shown.refresh_from_db()
        self.assertEqual(public, [shown.profile_image.name])
        with shown.profile_image.storage.open(shown.profile_image_original) as original:
            self.assertEqual(original.read(), picture())
        for person in (refused, draft, broken):
            person.refresh_from_db()
            self.assertTrue(person.profile_image.name.startswith('uploads/'))
        self.assertIn('MISSING', out)

        after = self.state()
        self.run_command('repair_data', '--apply')
        self.assertEqual(self.state(), after)

    def old_media(self, name, **values):
        tree = {'public': 'public_media', 'sensitive': 'sensitive_media'}.get(
            name.split('/')[0], 'media')
        path = name.split('/', 1)[1] if tree != 'media' else name
        self.old_file(tree, path, picture())
        media = Media.objects.create(person=self.person, media_type='photo')
        Media.objects.filter(pk=media.pk).update(file=name, **values)
        return media

    def test_repair_data(self):
        restricted = self.old_media('public/restricted.jpg', visibility='restricted')
        self.old_media('uploads/public.jpg', visibility='public')
        self.old_media('public/dirty.jpg', visibility='public')
        old = self.old_file('public_media', 'profiles/me.jpg', picture())
        portrait = self.person_with('profiles/me.jpg')
        orphan = self.old_file('public_media', 'orphan.jpg', b'left over')
        young = self.old_file('public_media', 'young.jpg', b'being saved')
        for path in (old, orphan):
            os.utime(path, (1, 1))
        Person.objects.filter(pk=self.person.pk).update(
            country='united states', name='Tom &amp; Jerry', legal_name='a &nbsp; b',
            aliases='x & y &amp; z', summary_narrative='5 &lt; 6 &gt; 4')
        other = Person.objects.create(name='Other', country='C')
        FamilyRelationship.objects.bulk_create([
            FamilyRelationship(person_a=self.person, person_b=other, relationship_type='parent'),
            FamilyRelationship(person_a=other, person_b=self.person, relationship_type='parent')])

        before = self.state()
        out = self.run_command('repair_data')
        self.assertEqual(self.state(), before)
        self.assertIn('nothing was changed', out)
        self.assertIn('contradict each other', out)
        self.assertIn('aliases: unclear', out)
        self.assertIn(f'person {self.person.pk}: media', out)

        out = self.run_command('repair_data', '--apply')
        self.assertIn('Failed: 0', out)
        self.assertNotIn(DEVICE, self.public_bytes())
        self.assertEqual(len(self.on_disk('public_media')), 4)  # 2 items, portrait, young
        self.assertTrue(young.exists())
        self.assertTrue(any('orphan' in n for n in self.on_disk('sensitive_media')))
        restricted.refresh_from_db()
        self.assertEqual(Path(restricted.file.path).read_bytes(), picture())
        portrait.refresh_from_db()
        self.assertTrue(portrait.profile_image_original)
        self.person.refresh_from_db()
        self.assertEqual(
            (self.person.country, self.person.name, self.person.legal_name,
             self.person.aliases, self.person.summary_narrative),
            ('USA', 'Tom & Jerry', 'a &nbsp; b', 'x & y &amp; z', '5 < 6 > 4'))

        after = self.state()
        self.assertIn('Changed: 0. Failed: 0', self.run_command('repair_data', '--apply'))
        self.assertEqual(self.state(), after)

    def test_repair_takes_an_uncleanable_photo_out_of_public_view(self):
        media = self.old_media('public/bad.jpg', visibility='public')
        (self.root / 'public_media' / 'bad.jpg').write_bytes(b'bad')
        self.run_command('repair_data', '--apply')
        media.refresh_from_db()
        self.assertEqual(media.visibility, 'restricted')
        self.assertEqual(self.on_disk('public_media'), [])
        self.assertEqual(Path(media.file.path).read_bytes(), b'bad')

    def test_repair_accepts_files_that_disappear(self):
        path = self.old_file('public_media', 'gone.jpg', b'x')
        real = os.path.getmtime

        def getmtime(name):
            if str(name) == str(path):
                path.unlink(missing_ok=True)
            return real(name)

        with mock.patch('cases.management.commands.repair_data.os.path.getmtime', getmtime):
            self.assertIn('Failed: 0', self.run_command('repair_data', '--apply'))
        self.old_media('public/a.jpg', visibility='public')
        with mock.patch('cases.files.master_of', return_value=None):
            self.assertIn('MISSING', self.run_command('repair_data'))

    def test_a_row_edited_in_the_meantime_is_left_alone(self):
        Person.objects.filter(pk=self.person.pk).update(country='edited')
        Command().set_column(Person, self.person.pk, 'country', 'pakistan', 'Pakistan')
        self.person.refresh_from_db()
        self.assertEqual(self.person.country, 'edited')
        Command().set_column(Person, self.person.pk, 'country', 'edited', 'Pakistan')
        self.person.refresh_from_db()
        self.assertEqual(self.person.country, 'Pakistan')

    def test_repair_goes_on_after_a_failure(self):
        for name in ('a', 'b'):
            self.old_media(f'public/{name}.jpg', visibility='restricted')
        with mock.patch('cases.files.settle_media', wraps=files.settle_media,
                        side_effect=[OSError('disk'), mock.DEFAULT]):
            out = self.run_command('repair_data', '--apply')
        self.assertIn('Changed: 1. Failed: 1', out)
        self.assertIn('Changed: 1. Failed: 0', self.run_command('repair_data', '--apply'))

    def test_old_import_is_listed(self):
        reports = [Report.objects.create(
            person=self.person, narrative='(No narrative provided in legacy data)',
            is_private=True, reporter_name=name) for name in ('R1', 'R2')]
        self.assertEqual(len(reports), 2)
        out = self.run_command('repair_data')
        self.assertIn('every report is private', out)
        self.assertIn('may have been merged', out)
