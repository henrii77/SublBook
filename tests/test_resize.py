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
    from resize_test_package.rendering.renderer import Decorations, Renderer


class Frames(unittest.TestCase):
    def setUp(self):
        self.view = Mock()
        self.g = Layout.measure(945, 22, 10.2, 0, {})
        self.layer = Decorations(self.view, "a")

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
        self.assertEqual(layer.mounted, range(168, 253))
        layer.fit_spacers(g, Region(0, 60), True)
        self.assertEqual(layer.mounted, range(53))
        layer.fit_spacers(replace(g, width=250), Region(0, 60), True)
        self.assertEqual(layer.mounted, range(500))
        layer.fit_spacers(g, Region(600, 660), True)
        layer.fit_spacers(g, Region(600, 660), False)
        self.assertEqual(layer.mounted, range(500))
        layer.source_lines(0, 1499, "x", "spacer", 0)
        self.view.lines.assert_called_once()
        layer.source_lines(1, 1500, "x", "spacer", 1)
        self.assertIsNone(layer.unwrapped)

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

    def test_reuse_stops_at_next_word_or_when_another_row_no_longer_fits(self):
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

        def reuse(width):
            return layer.reuse_continuations(replace(g, width=width), [line], "edge")

        self.assertTrue(reuse(944))
        self.assertFalse(reuse(915))  # the space no longer fits
        self.assertFalse(reuse(956))  # the next word fits
        layer.max_x = 905
        self.assertFalse(reuse(945))
        self.view.add_phantom.assert_called_once()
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
            "a": Mock(geometry=(self.g,)),
            "b": Mock(geometry=(replace(self.g, width=944),)),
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

    def test_ruler_during_motion_and_simultaneous_content_change(self):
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
        view.viewport_extent.return_value = (948, 650)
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
