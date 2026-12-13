"""Cruise and room type photos (schema 0010, core/images.py), on real MySQL.

Files go to a throwaway MEDIA_ROOT per test; the database stores only the path relative
to it. Seed: cruise 101 is OPEN, room types 1-7 have no photo.
"""

import shutil
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from core import images
from core.db import execute, fetch_value
from core.errors import Conflict, ValidationFailed

from . import catalog_admin, trips
from .test_operations import audit_count, last_audit
from .test_trips import TripTestCase
from .tests import SEED_TRIP

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 32
HAVEN = 1  # a room type id from the seed


def png(name="photo.png", data=PNG):
    return SimpleUploadedFile(name, data, content_type="image/png")


def trip_image(trip_id):
    return fetch_value("SELECT IMAGE_PATH FROM GSC_TRIP WHERE TRIP_ID = %s", [trip_id])


def type_image(type_id):
    return fetch_value("SELECT IMAGE_PATH FROM GSC_STATEROOM_TYPE WHERE STATEROOM_TYPE_ID = %s", [type_id])


class PhotoTestCase(TripTestCase):
    def setUp(self):
        super().setUp()
        self.media = Path(tempfile.mkdtemp())
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(shutil.rmtree, self.media, True)

    def files(self, folder="trips"):
        return sorted(p.name for p in (self.media / folder).glob("*")) if (self.media / folder).exists() else []


class SchemaTests(PhotoTestCase):
    def test_only_relative_paths_in_the_right_folder_are_stored(self):
        execute("UPDATE GSC_TRIP SET IMAGE_PATH = %s WHERE TRIP_ID = %s", ["trips/101-ab12cd34.jpg", SEED_TRIP])
        self.assertEqual(trip_image(SEED_TRIP), "trips/101-ab12cd34.jpg")
        for bad in ("/Users/me/photo.jpg", "../trips/101.jpg", "trips/../x.jpg", "http://x.test/a.jpg",
                    "trips/101.gif", "rooms/1-ab.jpg", "C:\\photos\\a.jpg"):
            with self.subTest(bad), self.assertRaises(ValidationFailed):
                execute("UPDATE GSC_TRIP SET IMAGE_PATH = %s WHERE TRIP_ID = %s", [bad, SEED_TRIP])
        with self.assertRaises(ValidationFailed):
            execute("UPDATE GSC_STATEROOM_TYPE SET IMAGE_PATH = %s WHERE STATEROOM_TYPE_ID = %s",
                    ["trips/1-ab.png", HAVEN])


class HelperTests(PhotoTestCase):
    def test_png_and_jpeg_are_saved_with_a_relative_path(self):
        path = images.save_image(png(), "trips", 7)
        self.assertRegex(path, r"^trips/7-[0-9a-f]{8}\.png$")
        self.assertEqual((self.media / path).read_bytes(), PNG)
        jpeg = images.save_image(SimpleUploadedFile("Beach.JPEG", JPEG), "rooms", 2)
        self.assertRegex(jpeg, r"^rooms/2-[0-9a-f]{8}\.jpg$")

    def test_rejects_other_types_large_files_and_renamed_files(self):
        cases = [
            ("photo.gif", PNG, "image_type"),
            ("photo.png", PNG + b"\0" * images.MAX_BYTES, "image_size"),
            ("photo.png", b"MZ not really a png", "image_type"),  # renamed file
            ("photo.jpg", PNG, "image_type"),  # PNG bytes under a .jpg name
        ]
        for name, data, code in cases:
            with self.subTest(name), self.assertRaises(ValidationFailed) as ctx:
                images.save_image(SimpleUploadedFile(name, data), "trips", 1)
            self.assertEqual(ctx.exception.code, code)
        self.assertEqual(self.files(), [])


class TripPhotoServiceTests(PhotoTestCase):
    def test_upload_replace_and_remove(self):
        trip_id = self.draft()
        self.assertTrue(trips.set_photo(self.ops.id, trip_id, png()))
        first = trip_image(trip_id)
        self.assertTrue((self.media / first).exists())
        audit = last_audit("TRIP_IMAGE_UPDATE")
        self.assertEqual(audit["ENTITY_KEY"], f"trip={trip_id}")
        self.assertEqual((audit["OLD_VALUES"], audit["NEW_VALUES"]), ({"image": None}, {"image": first}))

        trips.set_photo(self.ops.id, trip_id, png())
        second = trip_image(trip_id)
        self.assertNotEqual(first, second)
        self.assertEqual(self.files(), [Path(second).name])  # the old file is gone

        self.assertTrue(trips.set_photo(self.ops.id, trip_id, None))
        self.assertIsNone(trip_image(trip_id))
        self.assertEqual(self.files(), [])
        audits = audit_count()
        self.assertFalse(trips.set_photo(self.ops.id, trip_id, None))  # nothing to remove
        self.assertEqual(audit_count(), audits)

    def test_published_cruise_can_change_but_canceled_cannot(self):
        trips.set_photo(self.ops.id, SEED_TRIP, png())  # OPEN
        self.assertIsNotNone(trip_image(SEED_TRIP))

        trip_id = self.draft()
        trips.cancel(self.ops.id, trip_id)
        audits = audit_count()
        with self.assertRaises(Conflict):
            trips.set_photo(self.ops.id, trip_id, png())
        self.assertIsNone(trip_image(trip_id))
        self.assertEqual(audit_count(), audits)
        self.assertEqual(len(self.files()), 1)  # only cruise 101's; the refused upload was removed

    def test_deleting_a_draft_deletes_its_photo(self):
        trip_id = self.draft()
        trips.set_photo(self.ops.id, trip_id, png())
        trips.delete_draft(self.ops.id, trip_id)
        self.assertEqual(self.files(), [])


class RoomTypePhotoServiceTests(PhotoTestCase):
    def test_upload_and_remove(self):
        self.assertTrue(catalog_admin.set_room_type_photo(self.ops.id, HAVEN, png()))
        path = type_image(HAVEN)
        self.assertRegex(path, rf"^rooms/{HAVEN}-[0-9a-f]{{8}}\.png$")
        audit = last_audit("STATEROOM_TYPE_IMAGE_UPDATE")
        self.assertEqual((audit["ENTITY_TYPE"], audit["ENTITY_KEY"]), ("STATEROOM_TYPE", f"type={HAVEN}"))

        catalog_admin.set_room_type_photo(self.ops.id, HAVEN, None)
        self.assertIsNone(type_image(HAVEN))
        self.assertEqual(self.files("rooms"), [])

    def test_unknown_room_type_leaves_no_file(self):
        with self.assertRaises(Exception):
            catalog_admin.set_room_type_photo(self.ops.id, 999, png())
        self.assertEqual(self.files("rooms"), [])


class PhotoPageTests(PhotoTestCase):
    def test_ops_and_admin_upload_from_the_staff_pages(self):
        url = f"/staff/trips/{SEED_TRIP}/photo/"
        page = self.client.post(url, {"photo": png()}, follow=True)
        self.assertContains(page, "Photo saved.")
        self.assertContains(page, f'src="/media/{trip_image(SEED_TRIP)}"')

        admin = self.client_for("admin")
        page = admin.post(f"/staff/catalogs/rooms/{HAVEN}/photo/", {"photo": png()}, follow=True)
        self.assertContains(page, "Photo saved.")
        self.assertIsNotNone(type_image(HAVEN))

        page = admin.post(f"/staff/catalogs/rooms/{HAVEN}/photo/", {"action": "remove"}, follow=True)
        self.assertContains(page, "Photo removed.")
        self.assertIsNone(type_image(HAVEN))

    def test_finance_customers_and_guests_cannot_upload(self):
        for username in ("finance", "maya", None):
            client = self.client_for(username)
            for url in (f"/staff/trips/{SEED_TRIP}/photo/", f"/staff/catalogs/rooms/{HAVEN}/photo/"):
                with self.subTest(username=username, url=url):
                    response = client.post(url, {"photo": png()})
                    self.assertIn(response.status_code, (302, 403) if username is None else (403,))
        self.assertIsNone(trip_image(SEED_TRIP))
        self.assertIsNone(type_image(HAVEN))
        self.assertEqual(self.files() + self.files("rooms"), [])

    def test_get_is_refused_and_bad_files_get_a_message(self):
        self.assertEqual(self.client.get(f"/staff/trips/{SEED_TRIP}/photo/").status_code, 405)
        page = self.client.post(f"/staff/trips/{SEED_TRIP}/photo/", {"photo": png("x.png", b"not an image")}, follow=True)
        self.assertContains(page, "That file is not a real PNG or JPEG image.")
        page = self.client.post(f"/staff/trips/{SEED_TRIP}/photo/", {}, follow=True)
        self.assertContains(page, "Choose a PNG or JPEG image to upload.")
        self.assertIsNone(trip_image(SEED_TRIP))

    def test_public_pages_show_photos_only_when_set(self):
        guest = self.client_for(None)  # staff are sent to their own portal from public pages
        for url in ("/", "/cruises/", f"/cruises/{SEED_TRIP}/", "/staterooms/"):
            with self.subTest(url):
                self.assertNotContains(guest.get(url), 'class="photo')
        trips.set_photo(self.ops.id, SEED_TRIP, png())
        catalog_admin.set_room_type_photo(self.ops.id, HAVEN, png())
        for url, path in (("/", trip_image(SEED_TRIP)), ("/cruises/", trip_image(SEED_TRIP)),
                          (f"/cruises/{SEED_TRIP}/", trip_image(SEED_TRIP)), ("/staterooms/", type_image(HAVEN))):
            with self.subTest(url):
                self.assertContains(guest.get(url), f'src="/media/{path}"')
