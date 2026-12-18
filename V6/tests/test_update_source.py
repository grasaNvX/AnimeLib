import json
import unittest
from unittest.mock import patch

from AniLibV6 import updater
from AniLibV6.config import UPDATE_REPO, migrate_update_source


class UpdateSourceTests(unittest.TestCase):
    def test_legacy_sources(self):
        manifest = f"https://raw.githubusercontent.com/{UPDATE_REPO}/main/V6/release/version.json"
        for source in ("novinhox/AnimeLib", "https://github.com/NOVINHOX/AnimeLib.git",
                       manifest.replace("grasaNvX", "novinhox")):
            with self.subTest(source=source):
                self.assertEqual(updater.normalize_update_source(source)[0], manifest)
                self.assertEqual(migrate_update_source(source), source.replace("novinhox", "grasaNvX").replace("NOVINHOX", "grasaNvX"))

    def test_custom_sources(self):
        for source in ("other/AnimeLib", "https://github.com/novinhox/AnimeLib-fork",
                       "https://example.org/novinhox/AnimeLib/version.json", "release/version.json"):
            self.assertEqual(migrate_update_source(source), source)

    def test_relative_download(self):
        data = json.dumps({"version": "6.2.6", "url": "AniLibV6_update.zip"}).encode()
        with patch.object(updater, "_fetch_bytes", return_value=data):
            info = updater.check_remote_update("novinhox/AnimeLib", "6.2.5")
        self.assertTrue(info["available"])
        self.assertEqual(info["download_url"],
                         f"https://raw.githubusercontent.com/{UPDATE_REPO}/main/V6/release/AniLibV6_update.zip")
