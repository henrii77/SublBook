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
        DEFER_SETTLE,
        FRAME_MS,
        IDLE_MS,
        PROBE_MS,
        RESIZE_MS,
        Motion,
    )
    from monitor_test_package.rendering.layout import Layout


class ViewSettings(dict):
    set = dict.__setitem__
    erase = dict.__delitem__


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
            pref=Mock(return_value=False),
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

    def deferred_view(self):
        document.pref.return_value = True
        doc = self.doc
        doc.status = Mock()
        doc.scheme_files = ("local", "navigation")
        doc.renderer.doc = doc
        doc.renderer.view = doc.view
        doc.renderer.cells = {}
        doc.renderer.layout = Layout.measure(913, 24, 10.2, 0, {})
        settings = ViewSettings(
            word_wrap=True,
            wrap_width=0,
            wrap_width_style="min",
            rulers=doc.renderer.layout.ruler,
        )
        doc.view.settings.return_value = settings
        doc.draw.side_effect = lambda: document.Notebook.draw(doc)
        self.tick(PROBE_MS)
        return settings

    def test_drag_preserves_width_then_draws_once_at_latest_size(self):
        settings = self.deferred_view()
        initial = settings.copy()
        doc = self.doc
        doc.view.viewport_extent.return_value = (840, 600)
        self.tick(PROBE_MS)
        held = doc.motion.held
        self.assertEqual(settings["wrap_width_style"], "constant")
        self.assertAlmostEqual(settings["wrap_width"], (918 - 10.2 - 1) / 10.2)
        self.assertNotEqual(settings["rulers"], initial["rulers"])
        doc.renderer.pending = True
        doc.renderer.scrolled.return_value = True
        for size in ((620, 480), (940, 700), (880, 660)):
            self.now += DEFER_SETTLE * 0.7 - PROBE_MS / 1000
            doc.view.viewport_extent.return_value = size
            self.tick(PROBE_MS)
            self.assertIs(doc.motion.held, held)
        self.assertAlmostEqual(doc.motion.until - self.now, 0.020)
        # The last probe before the deadline must still leave the frame alone.
        self.now += (19 - PROBE_MS) / 1000
        self.tick(PROBE_MS)
        doc.draw.assert_not_called()
        doc.renderer.drain.assert_not_called()
        self.assertEqual(doc.motion.size, (880, 660))
        self.tick(PROBE_MS)
        self.assertIsNone(doc.motion.held)
        self.assertEqual(settings, initial)
        doc.renderer.scrolled.return_value = False
        self.tick(PROBE_MS)
        doc.draw.assert_called_once()

    def test_hold_uses_current_line_anchors_and_preserves_blank_caret(self):
        self.deferred_view()
        doc = self.doc
        view = doc.view
        layer = Mock()
        layer.name = "cell"
        layer.lines = [SimpleNamespace(a=0, b=6), SimpleNamespace(a=7, b=7)]
        layer.line_state = (0, 7, "source\n", "spacer", 1)
        layer.annotation_state = ((), "stroke", "color", "background")
        shifted = [SimpleNamespace(a=8, b=8), SimpleNamespace(a=9, b=9)]
        doc.renderer.cells = {"cell": layer}
        doc.renderer.prefetched_rows.return_value = SimpleNamespace(
            begin=lambda: 0, end=lambda: 20
        )
        view.change_count.return_value = 2
        view.get_regions.return_value = shifted
        view.text_to_layout.return_value = (50, 24)
        view.is_read_only.return_value = False
        view.sel.return_value = [SimpleNamespace(b=9)]
        view.line.return_value.empty.return_value = True
        view.viewport_extent.return_value = (1100, 680)
        self.tick(PROBE_MS)
        view.erase_regions.assert_called_once_with("cell")
        view.text_to_layout.assert_called_once_with(8)
        view.add_phantom.assert_called_once()
        self.now = doc.motion.until
        self.tick(PROBE_MS)
        view.erase_phantoms.assert_called_once_with(view.add_phantom.call_args.args[0])
        layer.annotate.assert_called_once_with(
            doc.renderer.layout, shifted, "stroke", "color", "background"
        )

    def test_removing_scrollbar_does_not_start_another_resize(self):
        self.deferred_view()
        extent = self.doc.view.viewport_extent
        extent.return_value = (710, 665)
        self.tick(PROBE_MS)
        self.now = self.doc.motion.until
        # The fixed column temporarily costs 15 pixels of viewport height.
        extent.side_effect = [(710, 665), (710, 680)]
        self.tick(PROBE_MS)
        extent.side_effect = None
        extent.return_value = (710, 680)
        self.tick(PROBE_MS)
        self.assertEqual(self.doc.motion.size, (710, 680))
        self.assertIsNone(self.doc.motion.held)
        self.doc.draw.assert_called_once()

    def test_edit_releases_hold_without_a_second_settle_draw(self):
        settings = self.deferred_view()
        initial = settings.copy()
        self.doc.view.viewport_extent.return_value = (710, 680)
        self.tick(PROBE_MS)
        self.doc.draw()
        self.assertEqual(settings, initial)
        self.assertFalse(self.doc.motion.until)
        self.now += DEFER_SETTLE
        self.tick(PROBE_MS)
        self.doc.renderer.draw.assert_called_once()

    def test_hidden_tab_releases_the_hold_and_redraws_when_visible(self):
        settings = self.deferred_view()
        settings["wrap_width"] = 72
        initial = settings.copy()
        view = self.doc.view
        view.viewport_extent.return_value = (710, 680)
        self.tick(PROBE_MS)
        self.assertEqual(settings["wrap_width"], 72)
        view.window().active_view_in_group.return_value = None
        self.tick(PROBE_MS)
        self.assertEqual(settings, initial)
        self.doc.draw.assert_not_called()
        view.window().active_view_in_group.return_value = view
        self.tick(IDLE_MS)
        self.doc.draw.assert_called_once()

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
