import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from AniLibV6.models import Entry, Episode
from AniLibV6.ui.window import MainWindow


class PlayerKeyboardIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch("AniLibV6.ui.window.CONFIG_FILE", Path(tmp) / "config.json"))
        self.enterContext(patch("AniLibV6.ui.window.CACHE_FILE", Path(tmp) / "cache.json"))
        self.enterContext(patch.object(MainWindow, "start_scan"))
        self.enterContext(patch.object(MainWindow, "check_for_updates"))
        self.win = MainWindow()
        self.player = self.win.player
        self.assertIsNotNone(self.player)
        self.ep = Episode(str(Path(tmp) / "episode.mp4"), "episode.mp4", None, 1, None)
        self.entry = Entry(tmp, "Test anime", "Test anime", 0, [self.ep])
        self.win.show()
        self.app.processEvents()
        self.addCleanup(self.win.close)
        self.addCleanup(self.player.stop_playback)

    def enter_player(self):
        # Exercise the real window/page transition; keep media decoding out of
        # these keyboard tests so they also run on machines without a codec.
        with patch.object(self.player, "open") as opened:
            self.win.play_builtin(self.entry, self.ep)
            opened.assert_called_once()
        self.app.processEvents()
        self.assertIs(self.win.stack.currentWidget(), self.player)

    def test_slash_and_typing_do_not_focus_search_or_open_browse(self):
        self.enter_player()
        self.assertFalse(self.win.nav.isEnabled())
        self.assertFalse(self.win.nav.isVisible())
        # Use Qt event delivery, including the player's ignored key propagation.
        QTest.keyClick(self.player, Qt.Key.Key_Slash)
        QTest.keyClicks(QApplication.focusWidget() or self.player, "qubt")
        QTest.qWait(250)
        self.assertFalse(self.win.search_edit.hasFocus())
        self.assertEqual(self.win.search_edit.text(), "")
        self.assertIs(self.win.stack.currentWidget(), self.player)

    def test_library_shortcuts_cannot_run_during_playback(self):
        self.enter_player()
        self.win.cur = self.entry
        with (
            patch.object(self.win, "pick_random") as random,
            patch.object(self.win, "_toggle_cur_fav") as favourite,
            patch.object(self.win, "open_settings") as settings,
            patch.object(self.win, "go_back") as back,
            patch.object(self.win, "resume_last_watched") as resume,
            patch.object(self.win, "play_next") as next_episode,
        ):
            QTest.keyClick(self.player, Qt.Key.Key_R)
            QTest.keyClick(self.player, Qt.Key.Key_Comma, Qt.KeyboardModifier.ControlModifier)
            # Even events arriving directly at the window cannot leak to the library.
            for key in (Qt.Key.Key_Slash, Qt.Key.Key_R, Qt.Key.Key_F, Qt.Key.Key_Escape, Qt.Key.Key_Space):
                QTest.keyClick(self.win, key)
            for action in (random, favourite, settings, back, resume, next_episode):
                action.assert_not_called()
        self.assertIs(self.win.stack.currentWidget(), self.player)

    def test_pending_search_and_scan_cannot_switch_player(self):
        self.win.search_edit.setText("pending search")
        self.assertTrue(self.win.search_timer.isActive())
        self.enter_player()
        self.assertFalse(self.win.search_timer.isActive())
        self.win.search_edit.setText("queued change")
        self.assertFalse(self.win.search_timer.isActive())
        self.win.run_search()  # Simulate a timeout already queued on entry.
        self.win._restored = False
        self.win.cfg["ui"]["last_page"] = 1
        self.win.restore_page()  # Simulate a late scan completion.
        QTest.qWait(250)
        self.assertIs(self.win.stack.currentWidget(), self.player)

    def test_player_shortcuts_and_library_search_after_exit(self):
        self.enter_player()
        with (
            patch.object(self.player, "toggle_pause") as pause,
            patch.object(self.player, "seek_by") as seek,
            patch.object(self.player, "change_volume") as volume,
            patch.object(self.player, "adjust_rate") as speed,
            patch.object(self.win, "toggle_fullscreen") as fullscreen,
        ):
            QTest.keyClick(self.player, Qt.Key.Key_Space)
            QTest.keyClick(self.player, Qt.Key.Key_Right)
            QTest.keyClick(self.player, Qt.Key.Key_Up)
            QTest.keyClick(self.player, Qt.Key.Key_BracketRight)
            QTest.keyClick(self.player, Qt.Key.Key_F)
            pause.assert_called_once()
            seek.assert_called_once_with(5000)
            volume.assert_called_once_with(5)
            speed.assert_called_once_with(0.1)
            fullscreen.assert_called_once()
        QTest.keyClick(self.player, Qt.Key.Key_Escape)
        self.assertEqual(self.win.stack.currentIndex(), 0)
        self.assertTrue(self.win.nav.isEnabled())
        QTest.keyClick(self.win, Qt.Key.Key_Slash)
        self.app.processEvents()
        self.assertTrue(self.win.search_edit.hasFocus())
        QTest.keyClicks(self.win.search_edit, "test")
        QTest.qWait(300)
        self.assertEqual(self.win.stack.currentIndex(), 1)
        self.assertEqual(self.win.search_edit.text(), "test")


if __name__ == "__main__":
    unittest.main()
