import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget

from AniLibV6.scanner import scan_library
from AniLibV6.ui.components import NavBar
from AniLibV6.ui.downloads import DownloadDialog, arguments, destination, find_git_bash


class Downloads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.win = QWidget()
        self.win.cfg = {"root": tmp.name}
        self.win.cur = None
        self.win.entries = []
        self.win.start_scan = Mock()
        self.win.toast = Mock()
        self.addCleanup(self.win.deleteLater)

    def test_scoop_git_bash(self):
        scoop = self.root / "scoop"
        git = scoop / "apps/git/current"
        (git / "bin").mkdir(parents=True)
        (git / "usr/bin").mkdir(parents=True)
        bash = git / "bin/bash.exe"
        bash.touch()
        with patch.dict(os.environ, {"SCOOP": str(scoop)}), patch(
            "AniLibV6.ui.downloads.shutil.which", return_value=None
        ):
            self.assertEqual(find_git_bash(), bash)

    def test_git_bash_on_path(self):
        git = self.root / "custom-git"
        (git / "bin").mkdir(parents=True)
        (git / "usr/bin").mkdir(parents=True)
        bash = git / "bin/bash.exe"
        bash.touch()
        with patch.dict(os.environ, {"SCOOP": str(self.root)}, clear=True), patch(
            "AniLibV6.ui.downloads.shutil.which",
            side_effect=lambda name: str(bash) if name == "bash.exe" else None,
        ):
            self.assertEqual(find_git_bash(), bash)

    def test_nav(self):
        bar = NavBar(Mock())
        self.assertFalse(bar.download.icon().isNull())
        self.assertEqual(
            bar.layout().indexOf(bar.download) + 1, bar.layout().indexOf(bar.gear)
        )

    def test_arguments(self):
        self.assertEqual(arguments("A", "", "best", False), ["-d", "-q", "best", "A"])
        self.assertEqual(arguments("A", "05", "best", False)[-2], "5")
        for value in ("0", "7-2", "1;exit", "-1", "3,4"):
            with self.assertRaises(ValueError):
                arguments("A", value, "best", False)

    def test_path(self):
        for title in ("..", "../outside", "NUL", "-U", ".hidden"):
            with self.assertRaises(ValueError):
                destination(self.root, title)
        self.assertEqual(destination(self.root, "A: B/C"), self.root / "A_ B_C")

    @patch("AniLibV6.ui.downloads.find_cli", side_effect=ValueError("Missing ani-cli"))
    def test_missing(self, cli):
        dialog = DownloadDialog(self.win)
        dialog.title.setText("Test")
        self.assertFalse(dialog.start.isEnabled())

    @patch("AniLibV6.ui.downloads.find_cli", return_value=["ani-cli"])
    @patch("AniLibV6.ui.downloads.subprocess.Popen")
    def test_launch_and_scan(self, popen, cli):
        dialog = DownloadDialog(self.win)
        title = "A & B $(test)"
        dialog.title.setText(title)
        dialog.episodes.setText("01 - 12")
        dialog.audio.setCurrentIndex(1)
        dialog.quality.setCurrentText("720p")
        dialog.start.click()
        folder = self.root / title
        self.assertTrue(folder.is_dir())
        self.assertEqual(
            popen.call_args.args[0],
            ["ani-cli", "-d", "-q", "720p", "--dub", "-e", "1-12", title],
        )
        self.assertEqual(popen.call_args.kwargs["cwd"], folder)
        self.assertEqual(popen.call_args.kwargs["env"]["ANI_CLI_DOWNLOAD_DIR"], ".")
        (folder / "Test Episode 1.mp4").touch()
        (folder / "Test Episode 1.vtt").touch()
        popen.return_value.poll.return_value = 0
        self.win.findChild(QTimer).timeout.emit()
        self.win.start_scan.assert_called_once()
        entries = scan_library(self.root)
        self.assertEqual(len(entries[0].episodes), 1)
        self.assertEqual(entries[0].episodes[0].number, 1)
