"""Exercise SublBook's real monitor with a deterministic Sublime timeout queue."""

import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

package = ModuleType("monitor_test_package")
package.__path__ = [str(Path(__file__).resolve().parents[1])]
with patch.dict(
    sys.modules,
    sublime=Mock(),
    sublime_plugin=SimpleNamespace(TextChangeListener=object),
    monitor_test_package=package,
):
    from monitor_test_package.editor import document
    from monitor_test_package.rendering.frames import (
        ACTIVE_MS,
        FRAME_MS,
        IDLE_MS,
        PROBE_MS,
        RESIZE_MS,
        Motion,
    )


class Monitor(unittest.TestCase):
    def setUp(self):
        self.now = 5
        self.pending = []
        patches = patch.multiple(
            document,
            monotonic=lambda: self.now,
            sublime=SimpleNamespace(
                set_timeout=lambda f, ms: self.pending.append((f, ms))
            ),
            BOOKS={},
            _monitor=0,
            check_style=Mock(),
            sync_keyboard=Mock(),
        )
        patches.start()
        self.addCleanup(patches.stop)
        self.doc = self.add_view(1)
        document.start_monitor()

    def add_view(self, key):
        view = Mock()
        view.id.return_value = key
        view.viewport_extent.return_value = (918.5, 680)
        window = view.window.return_value
        window.get_view_index.return_value = (0, 0)
        window.active_view_in_group.return_value = view
        renderer = Mock(row_windows={}, pending=False, scroll_until=0)
        renderer.scrolled.return_value = False
        doc = SimpleNamespace(
            view=view,
            renderer=renderer,
            motion=Motion(),
            invalid="",
            redraw=False,
            draw=Mock(),
        )
        doc.motion.sample((918, 680), self.now)
        doc.motion.active_until = self.now + 1
        document.BOOKS[key] = doc
        return doc

    def tick(self, expected):
        ((callback, delay),) = self.pending
        self.assertEqual(delay, expected)
        self.pending.clear()
        self.now += delay / 1000
        callback()

    def test_no_extra_maintenance_between_full_passes(self):
        self.tick(PROBE_MS)
        self.doc.renderer.pending = True
        self.doc.view.viewport_extent.return_value = (918.25, 680)
        for _ in range(ACTIVE_MS // PROBE_MS - 1):
            self.tick(PROBE_MS)
        self.doc.renderer.scrolled.assert_called_once()
        self.doc.renderer.drain.assert_not_called()
        self.doc.draw.assert_not_called()
        self.tick(PROBE_MS)
        self.doc.renderer.drain.assert_called_once()
        document.check_style.assert_called_once()

    def test_change_in_second_pane_draws_on_same_tick(self):
        other = self.add_view(2)
        self.tick(PROBE_MS)
        other.view.viewport_extent.return_value = (890, 680)
        self.tick(PROBE_MS)
        self.doc.draw.assert_not_called()
        other.draw.assert_called_once()
        self.assertEqual(other.motion.size, (890, 680))
        self.assertGreater(other.motion.until, self.now)
        self.tick(RESIZE_MS)
        other.draw.assert_called_once()

    def test_late_probe_keeps_original_deadline(self):
        self.tick(PROBE_MS)
        # Simulate a busy event loop. A late callback should leave just
        # three milliseconds for the full pass, even with no size change.
        self.now += (ACTIVE_MS - PROBE_MS - 3) / 1000
        self.tick(PROBE_MS)
        self.doc.renderer.scrolled.assert_called_once()
        self.tick(3)
        self.assertEqual(self.doc.renderer.scrolled.call_count, 2)
        self.doc.draw.assert_not_called()

    def test_closed_pane_does_not_hide_change_in_remaining_view(self):
        other = self.add_view(2)
        self.tick(PROBE_MS)
        self.doc.view.is_valid.return_value = False
        self.doc.view.viewport_extent.reset_mock()
        other.view.viewport_extent.return_value = (910, 680)
        self.tick(PROBE_MS)
        self.doc.view.viewport_extent.assert_not_called()
        other.draw.assert_called_once()

    def test_idle_height_change_and_scroll_deadline(self):
        self.doc.motion.active_until = 0
        self.tick(PROBE_MS)
        self.doc.view.viewport_extent.return_value = (918, 550)
        self.tick(ACTIVE_MS)
        self.doc.draw.assert_called_once()
        self.doc.renderer.row_windows = {"tall": True}
        self.now = self.doc.motion.until
        self.tick(RESIZE_MS)
        self.assertEqual(self.doc.draw.call_count, 2)
        self.tick(FRAME_MS)

    def test_hidden_tabs_stop_probing(self):
        self.tick(PROBE_MS)
        self.doc.view.window().active_view_in_group.return_value = None
        self.doc.view.viewport_extent.return_value = (900, 680)
        self.tick(PROBE_MS)
        self.doc.draw.assert_not_called()
        self.doc.view.viewport_extent.reset_mock()
        self.tick(IDLE_MS)
        self.doc.view.viewport_extent.assert_not_called()

    def test_close_and_reopen_cancels_old_probe(self):
        self.tick(PROBE_MS)
        old, _ = self.pending.pop()
        document.BOOKS.clear()
        document.start_monitor()
        self.add_view(1)
        self.doc.view.viewport_extent.reset_mock()
        old()
        self.doc.view.viewport_extent.assert_not_called()
        self.tick(PROBE_MS)
        document.BOOKS.clear()
        self.tick(PROBE_MS)
        self.assertFalse(self.pending)
