"""Exercise the resize path without loading a Sublime plugin host."""

import sys
import unittest
from dataclasses import replace
from math import ceil
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

from rendering.layout import INLINE, Layout
from rendering.markdown_preview import _render_markdown, render_markdown
from rendering.outputs import Outputs
from rendering.plan import PlanIndex
from rendering.table_layout import parsed_rows, table_preview


class Region:
    def __init__(self, a, b=None):
        self.a = a
        self.b = b if b is not None else a

    def begin(self):
        return self.a

    def end(self):
        return self.b

    def size(self):
        return self.b - self.a

    def empty(self):
        return self.a == self.b


# The plugin uses package-relative imports. Isolate them from other test
# modules and from the checkout directory name.
package = ModuleType("resize_test_package")
package.__path__ = [str(Path(__file__).resolve().parents[1])]
api = SimpleNamespace(
    Region=Region,
    PhantomSet=Mock(),
    Phantom=Mock(),
    NO_UNDO=1,
    HIDE_ON_MINIMAP=2,
    DRAW_NO_OUTLINE=4,
    LAYOUT_INLINE=0,
    load_settings=lambda _: {},
)
with patch.dict(sys.modules, sublime=api, resize_test_package=package):
    from resize_test_package.rendering import renderer as renderer_module
    from resize_test_package.rendering.renderer import Decorations, Renderer
    from resize_test_package.rendering.wraps import Row, WrapCache, predict


class WrappedResize(unittest.TestCase):
    def setUp(self):
        self.make_layer()

    def make_layer(self):
        self.g = Layout.measure(500, 20, 10, 0, {})
        self.view = Mock()
        self.view.add_phantom.side_effect = range(100, 200)
        self.layer = layer = Decorations(self.view, "cell")
        self.cache = WrapCache()
        layer.lines = [Region(0, 90)]
        layer.mounted = range(1)
        layer.line_state = (0, 90, "word " * 18, "left", 12)
        layer.annotation_state = (self.g.metrics, "edge", "#101010", "#202020")
        layer.geometry = (self.g, "source")
        layer.guide = self.g.guide
        layer.breaks = {0: [(40, 30), (80, 30)]}
        layer.wrap_ids = {0: [1, 2, 3, 4]}
        self.positions = {
            0: (45, 0),
            40: (445, 0),
            41: (55, 20),
            80: (445, 20),
            81: (55, 40),
            90: (145, 40),
        }
        self.view.text_to_layout.side_effect = self.positions.__getitem__
        self.cache.remember(layer, self.g)

    def test_word_reuse_changes_each_gap_and_keeps_left_ids(self):
        new = replace(self.g, width=503)
        rows = self.cache.propose(self.layer, new, 12)
        self.assertEqual(rows[0].breaks, ((40, 33), (80, 33)))
        self.layer.stage_wraps(rows)
        self.assertEqual(self.layer.wrap_ids, {0: [100, 2, 101, 4]})
        self.assertTrue(self.cache.verify(self.layer, new, rows))
        self.assertEqual(self.layer.geometry[0], new)
        self.view.erase_phantom_by_id.assert_not_called()
        self.view.run_command.assert_not_called()

    def test_word_offsets_are_per_break_and_stop_when_a_word_moves(self):
        row = Row(45, 145, ((40, 30), (79, 40)), (55, 55), None)
        text = "word " * 8 + "cat " + "word " * 9
        move = replace(self.g, width=501)
        self.assertEqual(predict(row, text, self.g, move).breaks, ((40, 31), (79, 41)))
        self.assertIsNone(predict(row, text, self.g, replace(self.g, width=550)))
        self.assertIsNone(predict(row, text, self.g, replace(self.g, width=480)))
        for suffix in ("\t", "é", "=", "🐈", "w" * 32):
            self.assertIsNone(predict(row, text + suffix, self.g, move))

    def test_code_can_reuse_breaks_only_within_both_column_limits(self):
        row = self.cache.entries[self.layer.name, self.g][0][0]
        text = "a.b, " * 18
        # This geometry fits 46 native columns and 41 inside the frame.
        new = replace(self.g, width=503)
        reused = predict(row, text, self.g, new)
        self.assertEqual(reused.breaks, ((40, 33), (80, 33)))
        self.assertEqual(predict(reused, text, new, self.g), row)
        # 499 crosses only the native boundary. 506 crosses only the padded
        # boundary. The previous break offsets would still fit in both cases.
        for width in (499, 506):
            self.assertIsNone(predict(row, text, self.g, replace(new, width=width)))
        for other in (
            row._replace(end=row.end + 1),
            row._replace(breaks=((40, 31), (80, 30))),
            row._replace(interval=(445, 455)),
        ):
            self.assertIsNone(predict(other, text, self.g, new))
        for char in ("界", "é", "\t"):
            self.assertIsNone(predict(row, char + text[1:], self.g, new))
        self.assertIsNone(predict(row, text, self.g, replace(new, fold=10)))

    def test_fractional_em_rounds_native_and_padded_limits_separately(self):
        old = replace(self.g, width=897, em=10.2)
        row = Row(45, 147, ((65, 164), (133, 133)), (55, 55), None)
        text = "item.field, " * 11 + "item.value1"
        self.assertIsNotNone(predict(row, text, old, replace(old, width=898)))
        self.assertIsNone(predict(row, text, old, replace(old, width=896)))

    def test_covered_margin_requires_every_mounted_row_to_fit(self):
        renderer = Renderer(SimpleNamespace(view=self.view, session=Mock()))
        layer = self.layer
        layer.breaks.clear()
        layer.unwrapped = self.g.right - self.g.padding
        renderer.cells["a"] = layer
        self.assertTrue(renderer.covered_margin(self.g))
        self.assertFalse(renderer.covered_margin(replace(self.g, width=499)))
        for name, bad in (
            ("extra", 24),
            ("guide", None),
            ("unwrapped", None),
            ("lines", []),
        ):
            with self.subTest(name=name), patch.object(layer, name, bad):
                self.assertFalse(renderer.covered_margin(self.g))

    def test_exact_reversal_does_not_reuse_ids_or_assume_glyph_width(self):
        layer = self.layer
        self.positions[41] = (65, 20)
        layer.line_state = (0, 90, "x" * 40 + "界" + "y" * 49, "left", 12)
        self.cache.remember(layer, self.g)
        layer.geometry = (replace(self.g, width=502), "source")
        layer.breaks = {0: [(39, 42), (80, 22)]}
        layer.wrap_ids = {0: [61, 62, 63, 64]}
        rows = self.cache.propose(layer, self.g, 12)
        layer.stage_wraps(rows)
        self.assertEqual(layer.wrap_ids[0], [100, 101, 102, 64])
        self.view.erase_phantom_by_id.assert_called_once_with(62)
        self.assertTrue(self.cache.verify(layer, self.g, rows))

    def test_reject_changed_input_or_frame(self):
        new = replace(self.g, width=501)
        self.assertIsNone(self.cache.propose(self.layer, new, 13))
        self.assertIsNone(self.cache.propose(self.layer, replace(new, em=11), 12))
        self.assertIsNone(self.cache.propose(self.layer, replace(new, width=950), 12))
        self.layer.previous_source = ("changed",)
        self.assertIsNone(self.cache.propose(self.layer, new, 12))
        self.layer.previous_source = None
        self.cache.clear()
        self.assertIsNone(self.cache.propose(self.layer, new, 12))

    def test_do_not_cache_incomplete_clipped_or_native_token_rows(self):
        self.cache.clear()
        self.cache.remember(self.layer, replace(self.g, margin=19))
        self.layer.wrap_ranges[0] = (445, 455)
        self.cache.remember(self.layer, self.g)
        self.layer.wrap_ranges.clear()
        self.layer.wrap_ids[0].pop()
        self.cache.remember(self.layer, self.g)
        self.assertFalse(self.cache.entries)

    def test_failed_native_check_discards_proposal_for_immediate_repaint(self):
        new = replace(self.g, width=502)
        for pt, bad in (
            (40, (444, 0)),
            (81, (54, 40)),
            (90, (155, 40)),
            (90, (145, 60)),
        ):
            with self.subTest(pt=pt):
                self.make_layer()
                rows = self.cache.propose(self.layer, new, 12)
                self.layer.stage_wraps(rows)
                self.positions[pt] = bad
                self.assertFalse(self.cache.verify(self.layer, new, rows))
                self.assertFalse(self.layer.wrap_ids)
                self.assertFalse(self.layer.breaks)
                self.assertEqual(self.layer.geometry[0], self.g)
                self.assertNotIn((self.layer.name, new), self.cache.entries)

    def test_input_changes_disqualify_previous_measurements(self):
        settings = {"font_size": 17, "font_options": [], "word_wrap": True}
        self.view.settings.return_value = settings
        self.view.folded_regions.return_value = []
        self.cache.clear()
        self.cache.remember(self.layer, self.g)
        self.assertTrue(self.cache.matches(self.view))
        for key, value in (
            ("font_options", ["no_liga"]),
            ("wrap_width", 70),
            ("font_size", 22),
            ("word_wrap", False),
            ("indent_subsequent_lines", True),
        ):
            with self.subTest(key=key), patch.dict(settings, {key: value}):
                self.assertFalse(self.cache.matches(self.view))
        self.view.folded_regions.return_value = [Region(5, 80)]
        self.assertFalse(self.cache.matches(self.view))

    def test_live_word_break_has_priority_over_old_measurements(self):
        layer = self.layer
        layer.geometry = (replace(self.g, width=499), "source")
        layer.wrap_ranges = {0: (435, 460)}
        layer.breaks = {0: [(39, 39)], 1: [(8, 25)]}
        self.assertIsNone(self.cache.propose(layer, self.g, 12))

    def test_bounded_per_view_lru(self):
        rows = self.cache.entries[self.layer.name, self.g][0]
        for i in range(100):
            self.cache.put(i, rows)
        self.assertNotIn(0, self.cache.entries)
        self.assertEqual(len(self.cache.entries), 96)
        self.cache.put("large", rows * 1000)
        self.assertLessEqual(self.cache.size, 4096)
        self.cache.put("large", rows * 1500)
        self.assertNotIn("large", self.cache.entries)
        self.cache.clear()
        self.assertEqual(self.cache.size, 0)

    def test_batch_writes_before_native_validation_and_repairs_failures(self):
        parts = [("a", 0, 2, 20), ("b", 22, 24, 40)]
        doc = SimpleNamespace(
            view=self.view,
            motion=SimpleNamespace(until=1),
            session=Mock(),
            model=SimpleNamespace(parts=parts),
        )
        r = Renderer(doc)
        r.gutter, r.buffer_change, r.viewport_height = False, 12, 600
        r.layout = replace(self.g, width=501)
        self.view.visible_region.return_value = Region(0, 40)
        self.view.viewport_position.return_value = (0, 0)
        r.index.previous = {k: Mock(preview=False) for k, *_ in parts}
        r.cells = {k: Mock(name=k, geometry=(self.g,), lines=[]) for k, *_ in parts}
        events = []

        def checked(layer, *_):
            events.append("check")
            if layer == r.cells["b"]:
                return False
            layer.geometry = (r.layout,)
            return True

        r.wraps = Mock()
        r.wraps.verify.side_effect = checked
        for layer in r.cells.values():
            layer.follows_width.return_value = False
            layer.stage_wraps.side_effect = lambda rows: events.append("stage")
        r.paint = Mock(side_effect=lambda *args: events.append("repair"))
        r.drain()
        self.assertEqual(events, ["stage", "stage", "check", "check", "repair"])
        self.assertEqual(r.last_painted, {"a", "b"})


class Frames(unittest.TestCase):
    def setUp(self):
        self.view = Mock()
        self.g = Layout.measure(945, 22, 10.2, 0, {})
        self.layer = Decorations(self.view, "a")

    def test_only_obsolete_wrap_pairs_are_removed_before_native_reflow(self):
        doc = SimpleNamespace(
            view=self.view, session=Mock(), motion=SimpleNamespace(until=0)
        )
        renderer = Renderer(doc)
        renderer.layout = self.g
        renderer.defer_resize = True
        renderer.wrap_width = Mock(columns=self.g.held_columns)
        target = replace(self.g, width=1905)
        layer = self.layer
        layer.geometry = (self.g, "url")
        layer.breaks = {1: [(83, 25)]}
        layer.wrap_ids = {1: [12, 13]}
        layer.wrap_ranges = {1: (895, 905)}
        current = Mock(geometry=(target,), breaks={1: [(180, 25)]})
        short = Mock(geometry=(self.g,), breaks={})
        renderer.cells = {"a": layer, "b": current, "c": short}

        self.assertFalse(renderer.commit_wrap_width(self.g))
        self.view.erase_phantoms.assert_not_called()

        def commit(layout, enabled):
            self.assertEqual(layout, target)
            self.assertTrue(enabled)
            self.assertFalse(layer.breaks or layer.wrap_ids or layer.wrap_ranges)
            self.assertCountEqual(
                [c.args[0] for c in self.view.erase_phantoms.call_args_list],
                [layer.wrap, layer.continuations],
            )

        renderer.wrap_width.update.side_effect = commit
        self.assertTrue(renderer.commit_wrap_width(target))
        current.clear_wraps.assert_not_called()
        short.clear_wraps.assert_not_called()
        self.view.erase_regions.assert_not_called()

    def test_release_paints_newly_exposed_cell_before_offscreen_neighbors(self):
        parts = [("a", 0, 2, 20), ("b", 22, 24, 40), ("c", 42, 44, 60)]
        doc = SimpleNamespace(
            view=self.view,
            session=Mock(),
            motion=SimpleNamespace(until=0),
            model=SimpleNamespace(parts=parts),
        )
        renderer = Renderer(doc)
        renderer.layout = self.g
        renderer.viewport_height = 600
        renderer.gutter = False
        renderer.index.previous = {k: Mock() for k, *_ in parts}
        renderer.cells = {k: Mock(lines=[], breaks={}) for k, *_ in parts}
        renderer.pending = {p[0]: p for p in parts}
        self.view.visible_region.return_value = Region(0, 14)
        self.view.viewport_position.return_value = (0, 0)
        self.view.text_to_layout.side_effect = lambda p: (0, 570 if p == 22 else 600)
        renderer.paint = Mock()
        # Even with the time budget exhausted, cell B has become visible.
        with patch.object(renderer_module, "BUDGET", 0):
            renderer.drain(reflow=True)
        self.assertEqual(renderer.last_painted, {"a", "b"})
        self.assertEqual(renderer.outputs.visible, {"a", "b"})
        self.assertEqual(list(renderer.pending), ["c"])

    def test_guide_compensates_for_zoom_and_has_a_narrow_fallback(self):
        for em in (7, 10.2, 14.4, 19.2):
            g = replace(self.g, em=em)
            self.assertEqual(g.guide_margin + ceil(em) - INLINE, g.margin)
            self.assertEqual(g.guide, replace(g, width=944).guide)
            self.assertIsNone(replace(g, margin=0).guide)
            self.assertIsNone(replace(g, width=70).guide)

    def test_only_measured_lines_can_follow_native_width(self):
        layer, g = self.layer, self.g
        layer.geometry = (g, "source")
        layer.guide = g.guide
        layer.lines = [Region(1, 3)]
        smaller = replace(g, width=944)
        self.assertFalse(layer.follows_width(smaller))
        layer.unwrapped = g.right - g.padding
        self.assertFalse(layer.follows_width(smaller))
        layer.unwrapped -= 1
        self.assertTrue(layer.follows_width(smaller))
        self.assertEqual(layer.geometry, (smaller, "source"))
        for change in ({"width": 700}, {"height": 23}, {"em": 11}, {"fold": 22}):
            self.assertFalse(layer.follows_width(replace(g, **change)))

    def test_tall_cell_spacers_cover_scroll_and_return_after_motion(self):
        layer, g = self.layer, self.g
        self.view.lines.return_value = [Region(3 * i, 3 * i + 2) for i in range(500)]
        layer.source_lines(0, 1499, "x", "spacer", 0)
        layer.geometry = (g, "x")
        layer.unwrapped = 300
        layer.fit_spacers(g, Region(600, 660), True)
        self.assertEqual(layer.mounted, range(200, 221))
        layer.fit_spacers(g, Region(0, 60), True)
        self.assertEqual(layer.mounted, range(21))
        layer.fit_spacers(replace(g, width=250), Region(0, 60), True)
        self.assertEqual(layer.mounted, range(500))
        layer.fit_spacers(g, Region(600, 660), True)
        layer.fit_spacers(g, Region(600, 660), False)
        self.assertEqual(layer.mounted, range(500))
        layer.source_lines(0, 1499, "x", "spacer", 0)
        self.view.lines.assert_called_once()
        layer.source_lines(1, 1500, "x", "spacer", 1)
        self.assertIsNone(layer.unwrapped)

    def test_header_reuse_is_bounded_by_the_original_native_guide(self):
        layer, g = self.layer, self.g
        layer.geometry = (g, "source")
        layer.guide = g.guide
        layer.lines = [Region(1, 3)]
        layer.unwrapped = 100
        self.assertTrue(layer.follows_width(replace(g, width=1000)))
        self.assertTrue(layer.follows_width(replace(g, width=1020)))
        self.assertFalse(layer.follows_width(replace(g, width=1100)))

    def test_prefetch_includes_rows_across_cell_boundaries(self):
        view = self.view
        view.rowcol.side_effect = lambda p: (p // 10, 0)
        view.text_point.side_effect = lambda r, c: r * 10 + c
        d = SimpleNamespace(view=view, motion=SimpleNamespace(until=0), session=Mock())
        r = Renderer(d)
        r.layout = self.g
        r.viewport_height = 880
        region = Region(100, 500)
        padded = r.prefetched_rows(region)
        self.assertEqual((padded.a, padded.b), (0, 900))
        d.motion.until = 1
        self.assertEqual(r.prefetched_rows(region).b, 660)

    def test_navigation_keeps_a_row_window_and_editing_restores_it(self):
        layer, g = self.layer, self.g
        self.view.lines.return_value = [Region(3 * i, 3 * i + 2) for i in range(500)]
        layer.source_lines(0, 1499, "x", "spacer", 0)
        layer.geometry = (g, "x")
        layer.unwrapped = 300
        region = Region(600, 660)
        self.assertTrue(layer.fit_spacers(g, region, True))
        self.assertEqual(layer.mounted, range(200, 221))
        self.assertTrue(layer.covers(Region(603, 650)))
        self.assertFalse(layer.covers(Region(690, 750)))
        self.assertFalse(layer.fit_spacers(g, region, False))
        self.assertEqual(layer.mounted, range(500))
        self.assertTrue(layer.fit_spacers(g, Region(1501, 1600), True))
        self.assertFalse(layer.mounted)
        self.assertFalse(layer.covers(region))
        layer.unwrapped = None
        self.assertFalse(layer.fit_spacers(g, region, True))
        self.assertEqual(layer.mounted, range(500))

    def test_reconcile_preserves_only_unchanged_continuations(self):
        view, layer, g = self.view, self.layer, self.g
        layer.wrap_ranges = {0: (900, 910), 1: (890, 900)}
        layer.breaks = {0: [(85, 21)], 1: [(84, 31)]}
        layer.wrap_ids = {0: [1, 2], 1: [3, 4]}
        layer.check_breaks = Mock(return_value=True)
        view.add_phantom.return_value = 5
        self.assertEqual(
            layer.reconcile(g, [Region(0, 100), Region(101, 205)], "edge"), {0}
        )
        self.assertEqual(layer.wrap_ids, {0: [5, 2]})
        view.erase_phantom_by_id.assert_called_once_with(4)
        view.erase_phantoms.assert_called_once_with(layer.wrap)

    def test_edit_tracks_both_anchors_and_rejects_a_changed_line(self):
        layer, view = self.layer, self.view
        source = "a" * 100 + "\n" + "b" * 100
        old = ((0, 201, source, "spacer", 0), [Region(0, 100), Region(101, 201)], None)
        layer.line_state = (0, 203, "a" * 99 + "z\nX\n" + "b" * 100, "spacer", 1)
        layer.wrap_ids = {0: [11, 12], 1: [13, 14]}
        layer.wrap_ranges = {0: (900, 910), 1: (900, 910)}
        layer.breaks = {0: [(85, 20)], 1: [(85, 20)]}
        layer.check_breaks = Mock(return_value=True)
        view.query_phantoms.return_value = [
            Region(85),
            Region(85, 86),
            Region(188),
            Region(188, 189),
        ]
        new = [Region(0, 100), Region(101), Region(103, 203)]
        self.assertEqual(layer.retain_after_edit(old, new, self.g), {2})
        self.assertEqual(layer.wrap_ids, {2: [13, 14]})
        self.assertEqual(
            [c.args[0] for c in view.erase_phantom_by_id.call_args_list], [11, 12]
        )

    def test_edit_requires_both_native_anchors_and_valid_glyph_positions(self):
        layer, view = self.layer, self.view
        source = "x" * 100
        old = ((0, 100, source, "spacer", 0), [Region(0, 100)], None)
        layer.line_state = (2, 102, source, "spacer", 1)
        layer.wrap_ids = {0: [11, 12]}
        layer.wrap_ranges = {0: (900, 910)}
        layer.breaks = {0: [(85, 20)]}
        layer.check_breaks = Mock(return_value=False)
        for regions in (
            [],
            [Region(-1), Region(87, 88)],
            [Region(87), Region(87, 87)],
            [Region(87), Region(88, 89)],
            [Region(87), Region(87, 88)],
        ):
            with self.subTest(regions=regions):
                view.query_phantoms.return_value = regions
                self.assertFalse(layer.retain_after_edit(old, [Region(2, 102)], self.g))
        layer.check_breaks.assert_called_once()
        view.erase_phantom_by_id.assert_not_called()

    def test_predicted_wraps_are_verified_and_removed_on_mismatch(self):
        view = self.view
        view.layout_to_text.return_value = 85
        view.substr.return_value = "x" * 147
        view.add_phantom.side_effect = range(8)
        positions = {
            0: (45, 0),
            85: (895, 0),
            86: (55, 22),
            170: (895, 22),
            171: (55, 44),
            200: (345, 44),
        }
        view.text_to_layout.side_effect = positions.__getitem__
        args = (Region(0, 200), self.g, "left", "right")
        self.assertEqual(self.layer.token_wraps(*args), [(85, 25), (170, 25)])
        positions[170] = (880, 22)
        self.assertIsNone(self.layer.token_wraps(*args))
        erased = [c.args[0] for c in view.erase_phantom_by_id.call_args_list]
        self.assertEqual(erased, [4, 5, 6, 7])
        view.substr.return_value = "abc\t界"
        self.assertIsNone(self.layer.token_wraps(*args))
        self.assertEqual(view.add_phantom.call_count, 8)

    def test_stable_token_keeps_left_spacers_and_replaces_right_edges(self):
        view, layer = self.view, self.layer
        g = replace(self.g, em=10)
        view.lines.return_value = [Region(0, 200)]
        layer.source_lines(0, 200, "x" * 200, "left", 0)
        positions = {
            0: (45, 0),
            85: (895, 0),
            86: (55, 22),
            170: (895, 22),
            171: (55, 44),
            200: (345, 44),
        }
        view.text_to_layout.side_effect = positions.__getitem__
        view.layout_to_text.return_value = 85
        view.substr.return_value = "x" * 147

        def paint(layout, moving):
            layer.paint(
                layout,
                [],
                layer.lines,
                "left",
                "edge",
                "#222222",
                None,
                (layout, "source"),
                moving,
                "#111111",
            )

        paint(g, False)
        self.assertEqual(layer.breaks, {0: [(85, 25), (170, 25)]})
        self.assertEqual(view.add_phantom.call_count, 4)
        view.reset_mock()
        paint(replace(g, width=g.width - 2), True)
        self.assertEqual(layer.breaks, {0: [(85, 23), (170, 23)]})
        view.erase_phantoms.assert_called_once_with(layer.wrap)
        self.assertEqual(
            [c.args[0] for c in view.add_phantom.call_args_list],
            [layer.wrap, layer.wrap],
        )
        view.layout_to_text.assert_not_called()
        # Adding a canvas image after the stroke can wrap it to another
        # row on a small shrink, before the renderer gets a resize event.
        for call in view.add_phantom.call_args_list:
            self.assertEqual(
                call.args[2], '<body style="padding-left:23px">edge</body>'
            )

        # Even if the breaks appear unchanged, a displaced first glyph
        # invalidates the fast path. Re-measure before displaying the row.
        view.reset_mock()
        positions[86] = (80, 22)
        layer.token_wraps = Mock(return_value=None)
        layer.wrap_rows = Mock(return_value=[(85, 24), (170, 24)])
        paint(replace(g, width=g.width - 1), True)
        layer.wrap_rows.assert_called_once()
        view.erase_phantoms.assert_any_call(layer.continuations)
        self.assertFalse(layer.wrap_ranges)

    def test_reuse_stops_at_next_word_but_allows_other_rows_to_reflow(self):
        layer = self.layer
        g = replace(self.g, em=10)
        source = "x" * 82 + " word tail"
        line = Region(0, len(source))
        self.view.substr.return_value = source
        self.view.text_to_layout.side_effect = {
            0: (45, 0),
            83: (875, 0),
            84: (55, 22),
            len(source): (135, 22),
        }.__getitem__
        layer.breaks = {0: [(83, 45)]}
        layer.measure_word(0, line, layer.breaks[0][0], g)

        layer.wrap_ids[0] = [1, 2]

        def reuse(width):
            return layer.reconcile(replace(g, width=width), [line], "edge")

        self.assertTrue(reuse(944))
        self.assertFalse(reuse(915))  # the space no longer fits
        self.assertFalse(reuse(956))  # the next word fits
        # A second, newly wrapping line is measured independently.
        layer.max_x = 905
        self.assertEqual(reuse(945), {0})
        self.assertEqual(self.view.add_phantom.call_count, 2)
        layer.wrap_ranges.clear()
        for suffix in ("word\ttail", "word 界"):
            self.view.substr.return_value = source[:83] + suffix
            layer.measure_word(0, line, (83, 45), g)
            self.assertFalse(layer.wrap_ranges)

    def test_clipped_preview_waits_for_visibility_but_edits_paint_immediately(self):
        parts = [("a", 0, 2, 20), ("b", 22, 24, 40)]
        doc = SimpleNamespace(
            view=self.view,
            motion=SimpleNamespace(until=10),
            session=Mock(),
            model=SimpleNamespace(parts=parts),
        )
        r = Renderer(doc)
        r.viewport_height = 600
        r.layout = self.g
        r.gutter = False
        r.paint = Mock()
        r.index.previous = {"a": Mock(preview=False), "b": Mock(preview=True)}
        r.cells = {
            "a": Mock(geometry=(self.g,), lines=[]),
            "b": Mock(geometry=(replace(self.g, width=944),), lines=[]),
        }
        r.cells["b"].follows_width.return_value = False
        self.view.visible_region.return_value = Region(0, 22)
        self.view.viewport_position.return_value = (0, 0)
        self.view.text_to_layout.return_value = (0, 600)
        r.drain()
        r.paint.assert_not_called()
        self.assertEqual(r.outputs.visible, {"a"})
        self.view.text_to_layout.return_value = (0, 599)
        r.drain()
        self.assertEqual(r.last_painted, {"b"})
        self.view.text_to_layout.return_value = (0, 610)
        r.pending["b"] = parts[1]
        r.drain()
        self.assertEqual(r.last_painted, {"b"})
        self.assertFalse(r.pending)

    def test_reflow_paints_newly_exposed_cells_before_returning(self):
        parts = [("a", 0, 2, 20), ("b", 22, 24, 40), ("c", 42, 44, 60)]
        doc = SimpleNamespace(
            view=self.view,
            motion=SimpleNamespace(until=10),
            session=Mock(),
            model=SimpleNamespace(parts=parts),
        )
        renderer = Renderer(doc)
        renderer.layout = self.g
        renderer.viewport_height = 600
        renderer.gutter = False
        renderer.index.previous = {k: Mock(preview=False) for k, *_ in parts}
        renderer.paint = Mock()
        for key, *_ in parts:
            layer = Mock(geometry=(replace(self.g, width=951),), lines=[])
            layer.follows_width.return_value = False
            layer.breaks = {0: [(3, 21)]}
            renderer.cells[key] = layer
        self.view.visible_region.return_value = Region(0, 14)
        self.view.viewport_position.return_value = (0, 0)
        # Cell A shrinks. Cell B becomes partially visible, C is still clipped.
        self.view.text_to_layout.side_effect = lambda p: (0, 570 if p == 22 else 600)
        renderer.drain()
        self.assertEqual(renderer.last_painted, {"a", "b"})
        self.assertEqual(renderer.outputs.visible, {"a", "b"})
        self.assertEqual(renderer.paint.call_count, 2)

    def test_viewport_rechecks_visible_rows_during_animated_scroll(self):
        parts = [(str(i), i * 100, i * 100 + 2, i * 100 + 98) for i in range(100)]
        doc = SimpleNamespace(
            view=self.view,
            motion=SimpleNamespace(until=0),
            session=Mock(),
            model=SimpleNamespace(parts=parts),
        )
        renderer = Renderer(doc)
        renderer.window = range(20)
        renderer.buffer_change = 2
        self.view.viewport_position.return_value = (0, 600)
        self.view.text_to_layout.return_value = (0, 570)
        self.view.visible_region.return_value = Region(500, 600)
        self.assertFalse(renderer.scrolled(1))
        self.assertEqual(renderer.resize_anchor, (2, (0, 600), 500, 570))
        self.view.visible_region.return_value = Region(2150, 2450)
        self.assertTrue(renderer.scrolled(1.05))
        self.view.text_to_layout.return_value = (0, 760)
        renderer.restore_anchor(2150, 570, (0, 600))
        self.view.set_viewport_position.assert_called_once_with((0, 790), False)

    def test_moving_folds_recheck_native_ranges_and_source_revision(self):
        view = self.view
        view.is_read_only.return_value = True
        view.folded_regions.return_value = [Region(1, 6)]
        parts = Mock()
        parts.selected.return_value = [("a", 0, 2, 5)]
        doc = SimpleNamespace(
            view=view,
            motion=SimpleNamespace(until=2),
            session=Mock(),
            markdown_previews={"a": "abc"},
            revision=0,
            active_cell="a",
            model=SimpleNamespace(parts=parts, cells={"a": {"source": "abc"}}),
            edit_markdown=Mock(),
        )
        renderer = Renderer(doc)
        renderer.sync_folds()
        renderer.sync_folds()
        parts.selected.assert_called_once()
        view.folded_regions.return_value = []
        renderer.sync_folds()
        view.fold.assert_called_once()
        doc.model.cells["a"]["source"] = "xyz"
        doc.revision += 1
        renderer.sync_folds()
        doc.edit_markdown.assert_called_once_with("a")
        self.assertFalse(doc.markdown_previews)

    def test_resize_preserves_outputs_only_until_settle_or_revision_change(self):
        doc = SimpleNamespace(
            view=self.view,
            motion=SimpleNamespace(until=0),
            session=Mock(),
            canvas="#333333",
        )
        renderer = Renderer(doc)
        renderer.theme = {"foreground": "#ffffff"}
        renderer.layout = self.g
        renderer.outputs.render = Mock(side_effect=["initial", "settled", "updated"])
        plan = SimpleNamespace(key="a", folded=False, output_revision=0)
        cell = {"outputs": [{"data": {"text/plain": "old"}}]}
        self.assertEqual(renderer.content(plan, cell), "initial")
        doc.motion.until = 5
        renderer.layout = replace(self.g, width=940)
        self.assertEqual(renderer.content(plan, cell), "initial")
        self.assertEqual(renderer.deferred, {"a"})
        doc.motion.until = 0
        self.assertEqual(renderer.content(plan, cell), "settled")
        doc.motion.until = 6
        renderer.layout = replace(self.g, width=910)
        plan.output_revision += 1
        self.assertEqual(renderer.content(plan, cell), "updated")
        self.assertEqual(renderer.outputs.render.call_count, 3)

    def make_frame(self):
        view = self.view
        settings = Mock()
        settings.get.side_effect = {"margin": -INLINE}.get
        view.settings.return_value = settings
        view.style.return_value = {"background": "#222222", "foreground": "#ffffff"}
        view.viewport_extent.return_value = (950, 600)
        view.visible_region.return_value = Region(0, 4)
        view.viewport_position.return_value = (0, 0)
        view.line_height.return_value = 22
        view.em_width.return_value = 10.2
        cell = {"source": "x", "cell_type": "code"}
        doc = SimpleNamespace(
            view=view,
            invalid=False,
            motion=SimpleNamespace(until=1),
            scheme_files=True,
            current=lambda: "a",
            markdown_previews={},
            folded=set(),
            canvas="#333333",
            marker_color="#000000",
            source_bg="#222222",
            session=SimpleNamespace(
                running=None, queued=set(), failed=set(), revisions={"a": 0}
            ),
            model=SimpleNamespace(parts=[("a", 0, 2, 3)], cells={"a": cell}),
        )
        renderer = Renderer(doc)
        renderer.cells["a"] = layer = Mock(lines=[])
        layer.geometry = (self.g,)
        renderer.paint = Mock()
        renderer.draw()
        return renderer, layer, settings, cell

    def test_history_repaints_unchanged_source_without_evicting_outputs(self):
        renderer, layer, _, _ = self.make_frame()
        renderer.doc.schedule = Mock()
        layer.lines = [Region(2, 3)]
        layer.annotation_state = (self.g.metrics, "edge", "canvas", "background")
        renderer.output_html["a"] = ("signature", "output")
        renderer.paint.reset_mock()
        renderer.draw()
        renderer.paint.assert_not_called()
        renderer.invalidate_annotations()
        renderer.doc.schedule.assert_called_once()
        self.assertIsNone(layer.annotation_state)
        renderer.draw()
        renderer.paint.assert_called_once()
        self.assertIn("a", renderer.output_html)

    def test_ruler_during_motion_and_simultaneous_content_change(self):
        renderer, layer, settings, cell = self.make_frame()
        view, doc = self.view, renderer.doc
        settings.set.assert_called_with("rulers", self.g.ruler)
        renderer.paint.reset_mock()
        view.viewport_extent.return_value = (950, 650)
        renderer.draw()
        renderer.paint.assert_not_called()
        layer.fill_viewport.assert_called_with(4)
        view.viewport_extent.return_value = (949, 650)
        renderer.draw()
        renderer.paint.assert_not_called()
        layer.follows_width.assert_called_once()
        settings.set.assert_called_with("rulers", replace(self.g, width=944).ruler)
        # Once all rows fit, keep a covered ruler until an output could
        # expose the source background between adjacent panels.
        layer.lines = [Region(2, 3)]
        layer.unwrapped = 55
        layer.extra = 0
        layer.guide = self.g.guide
        settings.set.reset_mock()
        view.viewport_extent.return_value = (948, 650)
        renderer.draw()
        settings.set.assert_not_called()
        renderer.output_html["a"] = ("signature", "output")
        renderer.draw()
        settings.set.assert_called_once_with("rulers", replace(self.g, width=943).ruler)
        renderer.output_html.clear()
        view.viewport_extent.return_value = (947, 650)
        doc.session.revisions["a"] += 1
        cell["source"] = "y"
        renderer.draw()
        renderer.paint.assert_called_once()
        plan = renderer.paint.call_args.args[0]
        self.assertEqual((plan.output_revision, plan.source), (1, "y"))


class Previews(unittest.TestCase):
    def test_share_payload_and_discard_stale_pages(self):
        outputs = Outputs(Mock(), PlanIndex())
        image = {"data": {"image/png": "one"}}
        slot = ("a", 0)
        digest = outputs.fingerprint(slot, image, 3)
        with patch("rendering.outputs.json.dumps", side_effect=AssertionError):
            self.assertEqual(outputs.fingerprint(slot, image, 3), digest)
        for owner in ("a", "b"):
            outputs.preview(owner, "render", output=image, fingerprint=digest)
        outputs.session.worker.send.assert_called_once()
        outputs.forget("b")
        self.assertTrue(
            outputs.complete({"key": next(iter(outputs.inflight)), "text": "ok"})
        )
        self.assertEqual(outputs.index.dirty, {"a"})
        outputs.table_images[slot] = "old"
        image["data"]["image/png"] = "two"
        self.assertNotEqual(outputs.fingerprint(slot, image, 4), digest)
        self.assertNotIn(slot, outputs.table_images)
        outputs.forget("a")
        outputs.collect()
        self.assertFalse(outputs.fingerprints)
        self.assertFalse(outputs.cache)

    def test_visible_requests_jump_queue_and_orphans_do_not_redraw(self):
        outputs = Outputs(Mock(), PlanIndex())
        for i in range(6):
            outputs.preview(str(i), "render", output=i)
        outputs.visible = {"5"}
        key = next(iter(outputs.dependencies["0"]))
        outputs.forget("0")
        self.assertFalse(outputs.complete({"key": key, "text": "late"}))
        self.assertEqual(outputs.session.worker.send.call_args.kwargs["output"], 5)
        self.assertEqual(len(outputs.inflight), 4)
        self.assertEqual(set(outputs.waiting), outputs.dependencies["4"])

    def test_table_reuses_parse_across_widths_but_bounds_input(self):
        raw = "<table><tr><td>Test</td></tr></table>"
        parsed_rows.cache_clear()
        for width in (420, 520):
            table_preview(raw, width, 10, "#111111", "#ffffff")
        self.assertIsNone(table_preview("x" * 128001, 420, 10, "#111111", "#ffffff"))
        self.assertEqual(parsed_rows.cache_info().misses, 1)
        self.assertEqual(parsed_rows.cache_info().hits, 1)

    def test_plain_markdown_uses_columns_but_tables_use_pixels(self):
        _render_markdown.cache_clear()
        node = SimpleNamespace(children=[])
        with patch(
            "rendering.markdown_preview.parse_markdown", return_value=node
        ) as parse:
            for width in (420, 421):
                style = (width, 10, "#111111", "#ffffff")
                render_markdown("prose", 40, style)
                render_markdown("a|b", 40, style)
            render_markdown("prose", 39, style)
            self.assertEqual(parse.call_count, 4)
        _render_markdown.cache_clear()
