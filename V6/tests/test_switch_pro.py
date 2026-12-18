import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from AniLibV6.controller import DEFAULT_BINDINGS, SwitchProInput, bindings_from_config, rebind
from AniLibV6.ui.dialogs import SettingsDialog
from AniLibV6.ui.window import MainWindow


class SwitchInputTests(unittest.TestCase):
    def test_exact_defaults_and_conflict_swap(self):
        self.assertEqual(list(DEFAULT_BINDINGS.values()), [
            "ZL", "ZR", "L", "R", "X", "A", "D-pad Left", "D-pad Right",
            "D-pad Up", "D-pad Down",
        ])
        changed = rebind(DEFAULT_BINDINGS, "play_pause", "A")
        self.assertEqual(changed["play_pause"], "A")
        self.assertEqual(changed["reset_speed"], "X")
        self.assertEqual(bindings_from_config(changed), changed)
        self.assertEqual(bindings_from_config({"play_pause": "invalid"}), DEFAULT_BINDINGS)

    def test_poll_reconnect_held_button_and_trigger_hysteresis(self):
        pad = SwitchProInput()
        api = pad.api = Mock()
        axis = {}
        buttons = {2}
        api.SDL_NumJoysticks.return_value = 2
        api.SDL_GameControllerTypeForIndex.side_effect = lambda i: (1, 5)[i]
        api.SDL_GameControllerOpen.return_value = 4
        api.SDL_GameControllerGetAttached.return_value = True
        api.SDL_GameControllerGetButton.side_effect = lambda _, i: i in buttons
        api.SDL_GameControllerGetAxis.side_effect = lambda _, i: axis.get(i, 0)
        self.assertEqual(pad.poll(), ())  # Ignore X already held at connection.
        api.SDL_GameControllerOpen.assert_called_once_with(1)
        self.assertEqual(pad.poll(), ())
        buttons.clear()
        self.assertEqual(pad.poll(), ())
        buttons.add(2)
        axis[4] = 17000
        self.assertEqual(pad.poll(), ("X", "ZL"))
        axis[4] = 12000
        self.assertEqual(pad.poll(), ())
        axis[4] = 0
        self.assertEqual(pad.poll(), ())
        axis[4] = 17000
        self.assertEqual(pad.poll(dispatch=False), ())
        self.assertEqual(pad.poll(), ())
        api.SDL_GameControllerGetAttached.return_value = False
        self.assertEqual(pad.poll(), ())
        self.assertFalse(pad.connected)

    def test_repeat_delay_release_no_catchup_and_single_press_actions(self):
        pad = SwitchProInput()
        api = pad.api = Mock()
        pad.pad = 4
        api.SDL_GameControllerGetAttached.return_value = True
        buttons, axis = set(), {}
        api.SDL_GameControllerGetButton.side_effect = lambda _, i: i in buttons
        api.SDL_GameControllerGetAxis.side_effect = lambda _, i: axis.get(i, 0)
        repeat = frozenset({"D-pad Up", "ZL", "L"})

        def sample(t, active=True):
            with patch("AniLibV6.controller.time.monotonic", return_value=t):
                return set(pad.poll(dispatch=active, repeat_buttons=repeat))

        self.assertEqual(sample(10), set())
        buttons.update({11, 2, 0, 9, 14})  # volume, play, reset, seek, next
        axis[4] = 17000
        self.assertEqual(sample(10.01), {"D-pad Up", "X", "A", "ZL", "L", "D-pad Right"})
        self.assertEqual(sample(10.429), set())
        self.assertEqual(sample(10.431), {"D-pad Up", "ZL", "L"})
        self.assertEqual(sample(10.58), set())
        self.assertEqual(sample(10.582), {"D-pad Up", "ZL", "L"})
        buttons.discard(11)
        axis[4] = 0
        self.assertEqual(sample(11.9), {"L"})  # One repeat, even after a stall.
        self.assertEqual(sample(11.91), set())
        self.assertEqual(sample(12, active=False), set())
        self.assertEqual(sample(12.5), set())  # Focus returned while still held.
        buttons.clear()
        self.assertEqual(sample(12.51), set())
        buttons.add(11)
        self.assertEqual(sample(12.52), {"D-pad Up"})
        self.assertEqual(sample(12.9), set())
        self.assertEqual(sample(12.941), {"D-pad Up"})

    def test_backend_optional(self):
        pad = SwitchProInput()
        with patch("AniLibV6.controller.C.CDLL", side_effect=OSError):
            self.assertFalse(pad.start())
            self.assertEqual(pad.poll(), ())


class SwitchPlayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_adjustments_keep_hidden_overlay_and_show_feedback(self):
        with (
            TemporaryDirectory() as tmp,
            patch("AniLibV6.ui.window.CONFIG_FILE", Path(tmp) / "config.json"),
            patch("AniLibV6.ui.window.CACHE_FILE", Path(tmp) / "cache.json"),
            patch.object(MainWindow, "start_scan"),
            patch.object(MainWindow, "check_for_updates"),
        ):
            win = MainWindow()
            self.enterContext(patch("AniLibV6.ui.player.T.animations", False))
            player = win.player
            self.assertIsNotNone(player)
            win.stack.setCurrentWidget(player)
            win.show()
            self.app.processEvents()
            player._fade_ui(False)
            player.hide_timer.stop()
            self.assertFalse(player.controls.isVisible())
            for action, feedback in (
                ("slower", "Speed"), ("faster", "Speed"), ("reset_speed", "Speed"),
                ("seek_back", "5s"), ("seek_forward", "5s"),
                ("volume_up", "Volume"), ("volume_down", "Volume"),
            ):
                with self.subTest(action=action):
                    player._controller_action(action)
                    self.assertFalse(player.controls.isVisible())
                    self.assertFalse(player.hide_timer.isActive())
                    self.assertIn(feedback, player.surface.osd_text)
            with patch.object(player, "toggle_pause") as pause:
                player._controller_action("play_pause")
                pause.assert_called_once()
                self.assertTrue(player.controls.isVisible())
            win.close()

    def test_player_dispatch_and_settings_persistence(self):
        with (
            TemporaryDirectory() as tmp,
            patch("AniLibV6.ui.window.CONFIG_FILE", Path(tmp) / "config.json"),
            patch("AniLibV6.ui.window.CACHE_FILE", Path(tmp) / "cache.json"),
            patch.object(MainWindow, "start_scan"),
            patch.object(MainWindow, "check_for_updates"),
        ):
            win = MainWindow()
            player = win.player
            self.assertIsNotNone(player)
            win.stack.setCurrentWidget(player)
            win.show()
            win.activateWindow()
            self.app.processEvents()
            player.entry = object()
            win.cfg["ui"]["skip_seconds"] = 10
            with (
                patch.object(player, "toggle_pause") as pause,
                patch.object(player, "seek_by") as seek,
                patch.object(player, "adjust_rate") as speed,
                patch.object(player, "set_rate") as set_rate,
                patch.object(player, "step_episode") as episode,
                patch.object(player, "change_volume") as volume,
                patch.object(win.controller, "poll", side_effect=lambda *, dispatch=True, repeat_buttons=frozenset(): tuple(DEFAULT_BINDINGS.values()) if dispatch else ()),
            ):
                player._poll_controller()  # Ignore first foreground sample.
                player._poll_controller()
                pause.assert_called_once()
                self.assertEqual([x.args[0] for x in seek.call_args_list], [-10000, 10000])
                self.assertEqual([x.args[0] for x in speed.call_args_list], [-0.1, 0.1])
                set_rate.assert_called_once_with(1.0, immediate=True)
                self.assertEqual([x.args[0] for x in episode.call_args_list], [-1, 1])
                self.assertEqual([x.args[0] for x in volume.call_args_list], [5, -5])

            # The actual settings controls capture a press and save the swap.
            settings = SettingsDialog(win)
            self.assertEqual(settings._controller_buttons["play_pause"].text(), "X")
            with patch.object(win.controller, "start", return_value=True), patch.object(
                win.controller, "poll", side_effect=[(), ("A",)]
            ):
                settings._controller_buttons["play_pause"].click()
                settings._capture_controller_button()
            self.assertEqual(settings._controller_buttons["play_pause"].text(), "A")
            self.assertEqual(settings._controller_buttons["reset_speed"].text(), "X")
            current = win.cfg["ui"]["controller_bindings"]
            settings._save_controller_button("volume_up", "Y")
            with patch.object(win.controller, "poll", return_value=()) as poll:
                player._poll_controller()
                self.assertEqual(poll.call_args.kwargs["repeat_buttons"],
                                 frozenset({"Y", "D-pad Down", "L", "R", "ZL", "ZR"}))
            self.assertEqual(current["play_pause"], "A")
            reloaded = MainWindow()
            self.assertEqual(reloaded.cfg["ui"]["controller_bindings"]["play_pause"], "A")
            settings._reset_controller_bindings()
            self.assertEqual(win.cfg["ui"]["controller_bindings"], DEFAULT_BINDINGS)
            player.entry = None
            settings.close()
            win.close()
