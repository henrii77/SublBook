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
        DRAG_MS,
        FRAME_MS,
        IDLE_MS,
        PROBE_MS,
        RESIZE_MS,
        WINDOW_THRESHOLD,
        Motion,
    )
    from monitor_test_package.rendering.hold import WrapWidth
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
                set_timeout=lambda f, ms: self.pending.append((f, ms)),
                active_window=Mock(),
            ),
            primary_button_down=Mock(return_value=False),
            BOOKS={},
            _monitor=0,
            _resize_watch=Mock(),
            check_style=Mock(),
            sync_keyboard=Mock(),
            pref=Mock(return_value=False),
        )
        patches.start()
        self.addCleanup(patches.stop)
        self.doc = self.add_view(1)
        document.sublime.active_window.return_value = self.doc.view.window()
        document.start_monitor()

    def add_view(self, key):
        view = Mock()
        view.id.return_value = key
        view.viewport_extent.return_value = (918.5, 680)
        window = view.window.return_value
        window.get_view_index.return_value = (0, 0)
        window.active_view_in_group.return_value = view
        renderer = Mock(defer_resize=False, row_windows={}, pending=False, scroll_until=0)
        renderer.scrolled.return_value = False
        doc = SimpleNamespace(
            view=view,
            renderer=renderer,
            model=SimpleNamespace(parts=range(1)),
            motion=Motion(),
            invalid="",
            redraw=False,
            draw=Mock(),
        )
        renderer.doc = doc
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
        doc.renderer.view = doc.view
        doc.renderer.defer_resize = True
        doc.renderer.cells = {}
        doc.renderer.layout = Layout.measure(913, 24, 10.2, 0, {})
        settings = ViewSettings(
            word_wrap=True,
            wrap_width=0,
            wrap_width_style="min",
            rulers=doc.renderer.layout.ruler,
        )
        doc.view.settings.return_value = settings
        doc.renderer.wrap_width = WrapWidth(doc.view)
        doc.renderer.wrap_width.update(doc.renderer.layout, True)
        doc.draw.side_effect = lambda: document.Notebook.draw(doc)
        self.tick(PROBE_MS)
        return settings

    def edge_press(self):
        # An async wake supersedes (but cannot unschedule) the main timer.
        old, _ = self.pending.pop()
        window, notify, interval = document._resize_watch.watch.call_args.args
        self.assertEqual(window, self.doc.view.window())
        self.assertEqual(interval, PROBE_MS)
        document.primary_button_down.return_value = True
        notify(window)
        old()

    def test_edge_press_pins_before_delayed_first_size_and_holds_through_reversal(self):
        self.deferred_view()
        doc = self.doc
        self.edge_press()
        held = doc.motion.held
        self.assertIsNotNone(held)
        self.assertTrue(doc.motion.dragging)
        self.assertEqual(doc.motion.size, (918, 680))
        for width in (918, 444, 1040, 1040, 790):
            self.now += 0.7
            doc.view.viewport_extent.return_value = (width, 680)
            self.tick(DRAG_MS)
            self.assertIs(doc.motion.held, held)
            doc.draw.assert_not_called()
        document.primary_button_down.return_value = False
        self.tick(DRAG_MS)
        self.assertIsNone(doc.motion.held)
        self.assertEqual(doc.motion.size, (790, 680))
        self.tick(PROBE_MS)
        doc.draw.assert_called_once()

    def test_outward_drag_finishes_before_the_next_timer(self):
        self.deferred_view()
        doc = self.doc
        self.edge_press()
        self.assertTrue(doc.motion.dragging)
        self.now += 1.27
        doc.view.viewport_extent.return_value = (1392, 680)
        document.primary_button_down.return_value = False
        self.tick(DRAG_MS)
        self.assertIsNone(doc.motion.held)
        self.assertEqual(doc.motion.size, (1392, 680))
        doc.draw.assert_called_once()

    def test_edge_press_only_pins_visible_deferred_views_in_the_active_window(self):
        self.deferred_view()
        window = self.doc.view.window()
        other = self.add_view(2)
        other.renderer.defer_resize = True
        hidden = self.add_view(3)
        hidden.view.window.return_value = window
        split = self.add_view(4)
        split.view.window.return_value = window
        split.renderer.view = split.view
        split.renderer.cells = {}
        split.renderer.layout = self.doc.renderer.layout
        split.renderer.defer_resize = True
        window.get_view_index.side_effect = lambda v: (int(v == split.view), 0)
        window.active_view_in_group.side_effect = [self.doc.view, split.view].__getitem__
        self.edge_press()
        self.assertTrue(self.doc.motion.dragging)
        self.assertTrue(split.motion.dragging)
        self.assertIsNone(other.motion.held)
        self.assertIsNone(hidden.motion.held)
        document.primary_button_down.return_value = False
        self.tick(DRAG_MS)
        self.assertFalse(self.doc.motion.dragging)
        self.doc.draw.assert_called_once()

    def test_no_early_hold_after_focus_switch_or_disabling_deferral(self):
        self.deferred_view()
        window = self.doc.view.window()
        document.sublime.active_window.return_value = Mock()
        document.resize_pressed(window)
        self.assertIsNone(self.doc.motion.held)
        self.tick(PROBE_MS)
        document.sublime.active_window.return_value = window
        self.doc.renderer.defer_resize = document.pref.return_value = False
        self.edge_press()
        self.assertIsNone(self.doc.motion.held)
        self.assertIsNone(document._resize_watch.watch.call_args.args[0])
        self.doc.draw.assert_not_called()

    def test_button_holds_through_pause_and_releases_on_final_size(self):
        settings = self.deferred_view()
        initial = settings.copy()
        doc = self.doc
        document.primary_button_down.assert_not_called()
        document.primary_button_down.return_value = True
        doc.view.viewport_extent.return_value = (810, 600)
        self.tick(PROBE_MS)
        held = doc.motion.held
        self.assertTrue(doc.motion.dragging)
        self.now += 1
        self.tick(DRAG_MS)
        self.assertIs(doc.motion.held, held)
        doc.redraw = True
        document.Notebook.draw_scheduled(doc)
        doc.draw.assert_not_called()
        document.primary_button_down.return_value = False
        doc.view.viewport_extent.return_value = (770, 600)
        self.tick(DRAG_MS)
        doc.draw.assert_called_once()
        self.assertEqual(doc.motion.size, (770, 600))
        self.assertEqual(settings, initial)
        self.assertFalse(doc.motion.dragging)
        self.assertFalse(doc.motion.until)
        self.assertFalse(doc.redraw)
        document.primary_button_down.reset_mock()
        self.tick(PROBE_MS)
        document.primary_button_down.assert_not_called()
        doc.draw.assert_called_once()

    def test_mouse_up_with_unchanged_size_draws_immediately(self):
        self.deferred_view()
        document.primary_button_down.side_effect = [True, False]
        self.doc.view.viewport_extent.return_value = (800, 680)
        self.tick(PROBE_MS)
        self.tick(DRAG_MS)
        self.doc.draw.assert_called_once()
        self.assertFalse(self.doc.motion.dragging)

    def test_button_state_shared_across_views_and_scoped_to_active_window(self):
        self.deferred_view()
        other = self.add_view(2)
        other.renderer.cells = {}
        other.renderer.view = other.view
        other.renderer.layout = self.doc.renderer.layout
        other.view.settings.return_value = ViewSettings()
        document.primary_button_down.return_value = True
        for doc in (self.doc, other):
            doc.view.viewport_extent.return_value = (720, 600)
        self.tick(PROBE_MS)
        document.primary_button_down.assert_called_once()
        self.assertTrue(self.doc.motion.dragging)
        self.assertFalse(other.motion.dragging)
        document.sublime.active_window.return_value = other.view.window()
        self.tick(DRAG_MS)
        self.doc.draw.assert_called_once()
        self.assertFalse(other.motion.dragging)

    def test_edit_during_drag_cancels_release_polling(self):
        settings = self.deferred_view()
        initial = settings.copy()
        document.primary_button_down.return_value = True
        self.doc.view.viewport_extent.return_value = (750, 600)
        self.tick(PROBE_MS)
        self.doc.draw()
        self.tick(DRAG_MS)
        self.assertFalse(self.doc.motion.dragging)
        self.assertEqual(settings, initial)
        self.doc.draw.assert_called_once()
        document.primary_button_down.assert_called_once()

    def test_timed_resize_preserves_width_then_draws_once_at_latest_size(self):
        settings = self.deferred_view()
        initial = settings.copy()
        doc = self.doc
        doc.view.viewport_extent.return_value = (840, 600)
        self.tick(PROBE_MS)
        held = doc.motion.held
        self.assertEqual(settings["wrap_width_style"], "constant")
        self.assertAlmostEqual(settings["wrap_width"], (918 - 10.2 - 1) / 10.2)
        self.assertEqual(settings, initial)
        doc.renderer.pending = True
        doc.renderer.scrolled.return_value = True
        for size in ((620, 480), (940, 700), (880, 660)):
            doc.view.viewport_extent.return_value = size
            self.tick(PROBE_MS)
            self.assertIs(doc.motion.held, held)
        self.assertAlmostEqual(doc.motion.until - self.now, 0.032)
        for _ in range(3):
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

    def test_wrapped_animation_waits_through_first_gap_and_scheduled_draw(self):
        settings = self.deferred_view()
        doc = self.doc
        doc.renderer.cells = {"url": SimpleNamespace(lines=[], breaks={2: [(84, 20)]})}
        initial = settings["wrap_width"]
        doc.view.viewport_extent.return_value = (1102, 680)
        self.tick(PROBE_MS)
        doc.redraw = True
        document.Notebook.draw_scheduled(doc)
        # The main loop was busy past the ordinary 15 ms deadline.
        self.now += 0.028
        self.tick(PROBE_MS)
        self.assertEqual(settings["wrap_width"], initial)
        doc.draw.assert_not_called()
        for width in (1256, 1409, 1910):
            doc.view.viewport_extent.return_value = (width, 680)
            self.tick(PROBE_MS)
        for _ in range(6):
            self.tick(PROBE_MS)
        doc.draw.assert_not_called()
        self.tick(2)
        doc.draw.assert_called_once()
        self.assertEqual(doc.motion.size, (1910, 680))
        self.assertFalse(doc.redraw)
        self.assertIsNone(doc.motion.held)

    def test_large_unwrapped_notebook_waits_for_animation_but_not_mouse_up(self):
        self.deferred_view()
        doc = self.doc
        doc.model.parts = range(WINDOW_THRESHOLD + 1)
        doc.view.viewport_extent.return_value = (900, 680)
        for _ in range(4):
            self.tick(PROBE_MS)
        doc.draw.assert_not_called()
        doc.view.viewport_extent.return_value = (850, 680)
        document.primary_button_down.return_value = True
        self.tick(PROBE_MS)
        self.assertTrue(doc.motion.dragging)
        document.primary_button_down.return_value = False
        self.tick(DRAG_MS)
        doc.draw.assert_called_once()

    def test_wrap_width_is_committed_before_any_resize_callback(self):
        settings = self.deferred_view()
        renderer = self.doc.renderer
        lock = renderer.wrap_width
        self.assertEqual(settings["wrap_width"], renderer.layout.held_columns)
        self.assertEqual(settings["wrap_width_style"], "constant")
        self.doc.view.viewport_extent.return_value = (600, 680)
        self.tick(PROBE_MS)
        self.assertEqual(settings["wrap_width"], renderer.layout.held_columns)
        narrower = Layout.measure(595, 24, 10.2, 0, {})
        renderer.draw.side_effect = lambda: lock.update(narrower, True)
        self.tick(PROBE_MS)
        self.tick(7)
        self.assertEqual(settings["wrap_width"], narrower.held_columns)
        lock.update(narrower, False)
        self.assertEqual(settings["wrap_width"], 0)
        self.assertEqual(settings["wrap_width_style"], "min")

    def test_custom_wrap_setting_survives_repaint_and_cleanup(self):
        settings = self.deferred_view()
        settings["wrap_width"] = 76
        renderer = self.doc.renderer
        renderer.wrap_width.update(renderer.layout, True)
        renderer.wrap_width.restore()
        self.assertEqual(settings["wrap_width"], 76)
        self.assertEqual(settings["wrap_width_style"], "min")

    def test_word_wrap_off_restores_the_original_view_settings(self):
        settings = self.deferred_view()
        settings["word_wrap"] = False
        renderer = self.doc.renderer
        renderer.wrap_width.update(renderer.layout, True)
        self.assertEqual(settings["wrap_width"], 0)
        self.assertEqual(settings["wrap_width_style"], "min")
        self.assertFalse(settings["word_wrap"])

    def test_hold_uses_current_line_anchors_and_preserves_blank_caret(self):
        self.deferred_view()
        doc = self.doc
        view = doc.view
        layer = Mock()
        layer.name = "cell"
        layer.breaks = {}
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
        self.tick(PROBE_MS)
        self.tick(7)
        view.erase_phantoms.assert_called_once_with(view.add_phantom.call_args.args[0])
        layer.annotate.assert_called_once_with(
            doc.renderer.layout, shifted, "stroke", "color", "background"
        )

    def test_ordinary_button_press_waits_for_a_size_change(self):
        doc = self.doc
        doc.motion.active_until = 0
        self.deferred_view()
        document.primary_button_down.return_value = True
        for _ in range(IDLE_MS // PROBE_MS - 1):
            self.tick(PROBE_MS)
        doc.renderer.scrolled.assert_called_once()
        self.tick(PROBE_MS)
        self.assertEqual(doc.renderer.scrolled.call_count, 2)
        document.primary_button_down.assert_not_called()
        doc.view.sel.assert_not_called()
        doc.view.has_non_empty_selection_region.assert_not_called()
        doc.view.erase_regions.assert_not_called()
        self.assertIsNone(doc.motion.held)
        doc.view.viewport_extent.return_value = (810, 600)
        self.tick(PROBE_MS)
        self.assertTrue(doc.motion.dragging)
        held = doc.motion.held
        doc.view.viewport_extent.return_value = (880, 600)
        self.tick(DRAG_MS)
        self.assertIs(doc.motion.held, held)
        doc.draw.assert_not_called()
        document.primary_button_down.return_value = False
        self.tick(DRAG_MS)
        doc.draw.assert_called_once()
        self.assertIsNone(doc.motion.held)

    def test_removing_scrollbar_does_not_start_another_resize(self):
        self.deferred_view()
        extent = self.doc.view.viewport_extent
        extent.return_value = (710, 665)
        self.tick(PROBE_MS)
        self.tick(PROBE_MS)
        # The fixed column temporarily costs 15 pixels of viewport height.
        extent.side_effect = [(710, 665), (710, 680)]
        self.tick(7)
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
        self.tick(PROBE_MS)
        self.tick(PROBE_MS)
        self.doc.renderer.draw.assert_called_once()

    def test_hidden_tab_releases_the_hold_and_redraws_when_visible(self):
        settings = self.deferred_view()
        settings["wrap_width"] = 72
        initial = settings.copy()
        view = self.doc.view
        document.primary_button_down.return_value = True
        view.viewport_extent.return_value = (710, 680)
        self.tick(PROBE_MS)
        self.assertEqual(settings["wrap_width"], 72)
        view.window().active_view_in_group.return_value = None
        self.tick(DRAG_MS)
        self.assertFalse(self.doc.motion.dragging)
        document.primary_button_down.assert_called_once()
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
        document.primary_button_down.assert_not_called()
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
