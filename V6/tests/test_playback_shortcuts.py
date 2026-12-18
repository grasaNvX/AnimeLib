import os
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from AniLibV6.ui.dialogs import SettingsDialog
from AniLibV6.ui.player import PlayerPage
from AniLibV6.ui.window import MainWindow


class PlaybackShortcuts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_enter_setting_and_playback(self):
        with (
            TemporaryDirectory() as tmp,
            patch("AniLibV6.ui.window.CONFIG_FILE", Path(tmp) / "config.json"),
            patch("AniLibV6.ui.window.CACHE_FILE", Path(tmp) / "cache.json"),
            patch.object(MainWindow, "start_scan"),
            patch.object(MainWindow, "check_for_updates"),
        ):
            win = MainWindow()
            player = PlayerPage(win)
            win.stack.addWidget(player)
            win.stack.setCurrentWidget(player)
            win.show()
            player.setFocus()
            self.app.processEvents()
            keys = Qt.Key
            mods = Qt.KeyboardModifier
            with patch.object(player, "toggle_pause") as pause:
                QTest.keyClick(player, keys.Key_Return)
                pause.assert_not_called()
                QTest.keyClick(player, keys.Key_Space)
                pause.assert_called_once()

                settings = SettingsDialog(win)
                self.assertFalse(settings.sw_enter_pause.isChecked())
                settings.sw_enter_pause.setChecked(True)
                self.assertTrue(win.cfg["ui"]["enter_play_pause"])
                reloaded = MainWindow()
                self.assertTrue(reloaded.cfg["ui"]["enter_play_pause"])

                pause.reset_mock()
                QTest.keyClick(player, keys.Key_Return)
                QTest.keyClick(player, keys.Key_Enter, mods.KeypadModifier)
                self.assertEqual(pause.call_count, 2)
                QTest.keyClick(player, keys.Key_Return, mods.ControlModifier)
                repeat = QKeyEvent(QEvent.Type.KeyPress, keys.Key_Return, mods.NoModifier, "\r", True)
                QApplication.sendEvent(player, repeat)
                self.assertEqual(pause.call_count, 2)
                QTest.keyClick(player, keys.Key_Space)
                self.assertEqual(pause.call_count, 3)

                settings.sw_enter_pause.setChecked(False)
                QTest.keyClick(player, keys.Key_Return)
                self.assertEqual(pause.call_count, 3)
                self.assertFalse(MainWindow().cfg["ui"]["enter_play_pause"])
