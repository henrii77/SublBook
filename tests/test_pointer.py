import sys
import unittest
from unittest.mock import Mock, patch

from editor import pointer


class Pointer(unittest.TestCase):
    def test_native_reader_uses_only_the_primary_button(self):
        read = Mock(side_effect=[True, False, OSError()])
        with patch.object(pointer, "_button_reader", return_value=read):
            self.assertTrue(pointer.primary_button_down())
            read.assert_called_once_with(0, 0)
            self.assertFalse(pointer.primary_button_down())
            self.assertFalse(pointer.primary_button_down())

    def test_other_platforms_and_missing_framework_use_timer(self):
        for platform in ("linux", "darwin"):
            with (
                self.subTest(platform=platform),
                patch.object(pointer.sys, "platform", platform),
                patch("ctypes.CDLL", side_effect=OSError()) as load,
            ):
                pointer._button_reader.cache_clear()
                pointer._resize_reader.cache_clear()
                self.addCleanup(pointer._button_reader.cache_clear)
                self.addCleanup(pointer._resize_reader.cache_clear)
                self.assertFalse(pointer.primary_button_down())
                self.assertFalse(pointer.primary_button_down())
                self.assertIsNone(pointer._resize_reader())
                self.assertEqual(load.call_count, int(platform == "darwin"))

    def test_horizontal_edges_include_corners_and_negative_screen_coordinates(self):
        windows = [(5, -1300, 20, 800, 700)]
        for x, y in [(-1300, 20), (-1304, 400), (-503, 400), (-496, 721)]:
            self.assertTrue(pointer._horizontal_edge(x, y, windows, 5))
        for x, y in [(-900, 20), (-511, 400), (-500, 730), (-490, 400), (-500, 0)]:
            self.assertFalse(pointer._horizontal_edge(x, y, windows, 5))

    def test_window_at_press_skips_stage_manager_thumbnails_but_respects_occlusion(self):
        thumbnail = (1, -290, 225, 194, 168)
        offscreen = (2, 10**9, 10**9, 1, 1)
        editor = (3, 33, 30, 1666, 1042)
        self.assertTrue(pointer._horizontal_edge(1698, 400, [thumbnail, offscreen, editor], 3))
        for covered in ((4, 33, 30, 1666, 1042), (3, 0, 0, 1900, 1050)):
            self.assertFalse(pointer._horizontal_edge(1698, 400, [covered, editor], 3))


class ResizeWatch(unittest.TestCase):
    def setUp(self):
        self.watch = pointer.ResizeWatch()
        self.edge = Mock(return_value=True)
        self.button = Mock(return_value=False)
        self.notify = Mock()
        self.api = Mock()
        self.enterContext(patch.dict(sys.modules, sublime=self.api))
        self.enterContext(patch.object(pointer, "primary_button_down", self.button))
        self.enterContext(
            patch.object(pointer, "_resize_reader", return_value=self.edge)
        )
        self.watch.watch(1, self.notify, 8)
        self.poll = self.api.set_timeout_async.call_args.args[0]

    def press(self):
        self.button.return_value = True
        self.poll()

    def test_one_main_thread_signal_per_edge_press(self):
        self.watch.watch(1, self.notify, 8)
        self.api.set_timeout_async.assert_called_once()
        self.poll()
        self.edge.assert_not_called()
        self.press()
        self.poll()
        self.edge.assert_called_once()
        self.notify.assert_not_called()
        self.api.set_timeout.assert_called_once()
        self.api.set_timeout.call_args.args[0]()
        self.notify.assert_called_once_with(1)

    def test_drag_from_text_to_edge_never_starts_a_hold(self):
        self.edge.return_value = False
        self.press()
        self.edge.return_value = True
        self.poll()
        self.edge.assert_called_once()
        self.api.set_timeout.assert_not_called()

    def test_focus_change_during_a_drag_skips_window_lookup(self):
        self.button.return_value = True
        self.watch.watch(2, self.notify, 8)
        self.api.set_timeout_async.call_args.args[0]()
        self.edge.assert_not_called()
        self.api.set_timeout.assert_not_called()

    def test_released_or_replaced_press_cannot_reach_the_editor(self):
        self.press()
        deliver = self.api.set_timeout.call_args.args[0]
        self.button.return_value = False
        deliver()
        self.poll()
        self.press()
        deliver()
        self.notify.assert_not_called()

    def test_stopped_watch_invalidates_queued_poll_and_wake_even_after_reopen(self):
        self.press()
        deliver = self.api.set_timeout.call_args.args[0]
        self.watch.watch(None, self.notify, 8)
        self.watch.watch(1, self.notify, 8)
        self.api.reset_mock()
        deliver()
        self.poll()
        self.api.set_timeout_async.assert_not_called()
        self.notify.assert_not_called()

    def test_failed_edge_read_leaves_viewport_monitor_in_control(self):
        self.edge.side_effect = OSError()
        self.press()
        self.api.set_timeout.assert_not_called()

    def test_no_poll_without_native_geometry(self):
        self.api.reset_mock()
        with patch.object(pointer, "_resize_reader", return_value=None):
            self.watch.watch(2, self.notify, 8)
        self.api.set_timeout_async.assert_not_called()
