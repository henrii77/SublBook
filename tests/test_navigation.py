"""Notebook navigation across delayed paints and Goto Anything previews."""

import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

package = ModuleType("navigation_test_package")
package.__path__ = [str(Path(__file__).resolve().parents[1])]
with patch.dict(
    sys.modules,
    sublime=Mock(),
    sublime_plugin=SimpleNamespace(EventListener=object, TextChangeListener=object),
    navigation_test_package=package,
):
    from navigation_test_package.editor import document, events, movement, selection
    from navigation_test_package.rendering.renderer import Renderer


class MovementTests(unittest.TestCase):
    class Selection(list):
        add_all = list.extend

    @staticmethod
    def region(a, b=None, xpos=-1):
        b = a if b is None else b
        return SimpleNamespace(
            a=a,
            b=b,
            xpos=xpos,
            empty=lambda: a == b,
            begin=lambda: min(a, b),
            end=lambda: max(a, b),
        )

    def setUp(self):
        from core.notebook import Model, blank

        self.model = Model({"nbformat": 4, "cells": [dict(blank(), source="word " * 6), blank()]})
        self.view = Mock()
        self.sel = self.Selection()
        self.view.sel.return_value = self.sel
        self.view.line_height.return_value = 24
        self.view.substr.return_value = "w"
        self.doc = SimpleNamespace(model=self.model, view=self.view)
        self.controller = movement.Movement(self.doc)
        self.start, self.end = self.model.parts[0][2:]
        mock_region = patch.object(movement, "R", self.region)
        mock_region.start()
        self.addCleanup(mock_region.stop)

    def test_standard_and_vintage_use_same_visible_rows(self):
        start, end = self.start, self.end
        self.view.text_to_layout.side_effect = {
            start: (45, 48),
            start + 10: (147, 48),
            start + 11: (55, 72),
            start + 20: (147, 72),
            start + 21: (55, 96),
            end: (146, 96),
        }.__getitem__
        self.view.layout_to_text.side_effect = lambda xy: {
            60: start,
            84: start + 10,
            108: start + 20,
        }[xy[1]]
        for extend in (False, True):
            self.sel[:] = [self.region(start)]
            for delta, offset in ((1, 11), (1, 21), (1, 21), (-1, 11), (-1, 0), (-1, 0)):
                if extend:
                    self.controller.motion("move", dict(by="lines", forward=delta > 0, extend=True))
                else:
                    self.controller.vertical(delta)
                r = self.sel[0]
                self.assertEqual(
                    (r.a, r.b, r.xpos), (start if extend else start + offset, start + offset, 45)
                )

    def test_multiple_origins_survive_reversed_motion(self):
        last = self.model.parts[1][2]
        self.sel[:] = [self.region(self.start), self.region(last)]
        self.controller.begin()
        self.sel[:] = [self.region(last, 0), self.region(0, last + 1)]
        self.controller.constrain()
        self.assertEqual([(r.a, r.b) for r in self.sel], [(self.end, self.start), (last, last)])
        self.controller.finish()
        self.assertFalse(self.controller.origins)

    def test_edit_validation_is_atomic_across_cells(self):
        last = self.model.parts[1][2]
        regions = [self.region(self.start), self.region(last)]
        self.assertTrue(selection.editable(self.model, regions))
        for direction in (-1, 1):
            self.assertFalse(selection.editable(self.model, regions, direction))
        self.assertFalse(selection.editable(self.model, [self.region(last, self.start)]))

    def test_preferred_column_survives_a_short_line(self):
        self.view.text_to_layout.side_effect = {
            self.start: (45, 0),
            self.start + 3: (75, 0),
            self.start + 5: (55, 24),
            self.start + 10: (75, 48),
            self.end: (120, 48),
        }.__getitem__
        self.view.layout_to_text.side_effect = [self.start + 5, self.start + 10]
        self.sel[:] = [self.region(self.start + 3)]
        self.controller.vertical(1)
        self.controller.vertical(1)
        self.view.layout_to_text.assert_called_with((75, 60))
        self.assertEqual(self.sel[0].b, self.start + 10)

    def test_selection_collapses_at_edge_unless_extending(self):
        self.view.text_to_layout.return_value = (45, 0)
        self.sel[:] = [self.region(self.end, self.start)]
        self.controller.vertical(-1, extend=True)
        self.assertEqual(self.sel[0].a, self.end)
        self.controller.vertical(-1)
        self.assertTrue(self.sel[0].empty())
        self.assertEqual(self.sel[0].b, self.start)

    def test_cut_clips_only_the_last_line_and_blocks_empty_cells(self):
        last = self.model.parts[1][2]
        with patch.object(selection, "R", self.region):
            self.sel[:] = [self.region(self.start)]
            self.view.full_line.return_value = self.region(self.start, self.end + 1)
            clipped = selection.cut_lines(self.doc)
            self.assertEqual((clipped[0].a, clipped[0].b), (self.start, self.end))
            self.view.full_line.return_value = self.region(self.start, self.start + 3)
            self.assertIsNone(selection.cut_lines(self.doc))
            self.sel[:] = [self.region(last)]
            self.view.full_line.return_value = self.region(last, last + 1)
            self.assertEqual(selection.cut_lines(self.doc), [])

    def test_mouse_drag_stays_in_anchor_cell_but_click_can_switch(self):
        last = self.model.parts[1][2]
        self.doc.invalid = ""
        self.doc.markdown_previews = {}
        self.doc.active_cell = self.model.keys()[0]
        self.doc.current = lambda: self.model.at(self.sel[0].b)
        self.doc.schedule = Mock()
        self.sel[:] = [self.region(self.start, last)]
        self.view.has_non_empty_selection_region.return_value = True
        self.controller.selection_changed()
        self.assertEqual(self.sel[0].b, self.end)
        self.view.has_non_empty_selection_region.return_value = False
        self.sel[:] = [self.region(last)]
        self.controller.selection_changed()
        self.assertEqual(self.sel[0].b, last)
        self.doc.schedule.assert_called_once()


class BottomJump(unittest.TestCase):
    def setUp(self):
        self.y = 0
        self.height = 52021
        v = self.view = Mock()
        v.settings.return_value = {"subl_book_command": True}
        v.is_read_only.return_value = True
        v.viewport_extent.return_value = (1906, 962)
        v.layout_extent.side_effect = lambda: (1906, self.height)
        v.viewport_position.side_effect = lambda: (0, self.y)
        v.set_viewport_position.side_effect = self.move
        v.visible_region.return_value = SimpleNamespace(
            begin=lambda: 10, end=lambda: 19
        )
        v.text_to_layout.return_value = (0, 100)
        d = self.doc = Mock(invalid="", motion=SimpleNamespace(until=0))
        d.view = v
        d.current.return_value = "last"
        d.model.parts = [("first", 0, 2, 8), ("last", 10, 12, 19)]
        d.renderer = self.renderer = Renderer(d)
        self.renderer.buffer_change = 1
        self.renderer.cells["last"] = Mock(lines=[])

    def move(self, pos, animate):
        self.assertFalse(animate)
        self.y = pos[1]

    def test_last_follows_async_output_until_finished(self):
        document.Notebook.action(self.doc, "last")
        self.doc.focus.assert_called_once_with("last", scroll=False)
        self.doc.schedule.assert_called_once()
        self.assertEqual(self.y, 51059)
        self.renderer.outputs.inflight.add("preview")
        self.height += 463
        self.renderer.drain()
        self.assertEqual(self.y, 51522)
        self.renderer.outputs.inflight.clear()
        self.height += 422
        self.renderer.drain()
        self.assertEqual(self.y, 51944)
        self.assertIsNone(self.renderer.bottom_jump)

    def test_manual_scroll_or_selection_change_cancels_jump(self):
        for reason in ("scroll", "selection", "edit"):
            with self.subTest(reason=reason):
                self.view.is_read_only.return_value = reason != "edit"
                self.doc.current.return_value = (
                    "first" if reason == "selection" else "last"
                )
                self.renderer.jump_to_bottom()
                if reason == "scroll":
                    self.y -= 90
                before = self.y
                self.height += 400
                self.renderer.drain()
                self.assertEqual(self.y, before)
                self.assertIsNone(self.renderer.bottom_jump)


class AutoOpen(unittest.TestCase):
    def setUp(self):
        self.listener = events.SublBookEvents()
        self.pending = []
        self.setup = []
        self.opened = Mock()
        callbacks = patch.multiple(
            events,
            sublime=SimpleNamespace(set_timeout=lambda cb, ms: self.pending.append(cb)),
            pref=lambda name, default: True,
            ensure=self.setup.append,
            open_book=self.opened,
        )
        callbacks.start()
        self.addCleanup(callbacks.stop)
        v = self.view = Mock()
        v.file_name.return_value = "Edge Cases.ipynb"
        v.is_loading.return_value = v.is_dirty.return_value = False
        self.settings = {}
        v.settings.return_value = SimpleNamespace(
            get=self.settings.get, set=self.settings.__setitem__
        )
        self.sheet = v.sheet.return_value
        self.sheet.is_transient.return_value = False
        w = self.window = v.window.return_value
        w.get_view_index.return_value = (0, 1)
        w.active_view.return_value = v
        w.transient_view_in_group.return_value = None

    def test_preview_load_waits_for_tab_activation(self):
        self.sheet.is_transient.return_value = True
        self.window.get_view_index.return_value = (0, -1)
        self.window.transient_view_in_group.return_value = self.view
        self.listener.on_load(self.view)
        self.assertFalse(self.pending)
        self.sheet.is_transient.return_value = False
        self.window.get_view_index.return_value = (0, 1)
        self.window.transient_view_in_group.return_value = None
        self.listener.on_activated(self.view)
        self.pending.pop()()
        self.setup.pop()()
        self.opened.assert_called_once_with(self.window, "Edge Cases.ipynb", self.view)

    def test_detached_view_loses_transient_flag_before_becoming_invalid(self):
        self.listener.on_load(self.view)
        self.window.get_view_index.return_value = (-1, -1)
        self.pending.pop()()
        self.assertFalse(self.setup)
        self.assertFalse(self.settings)

    def test_existing_tab_used_as_preview_cannot_steal_focus(self):
        self.listener.on_load(self.view)
        self.window.transient_view_in_group.return_value = self.view
        self.pending.pop()()
        self.assertFalse(self.setup)

    def test_switching_tabs_during_setup_allows_a_later_retry(self):
        self.listener.on_load(self.view)
        self.pending.pop()()
        self.window.active_view.return_value = Mock()
        self.setup.pop()()
        self.opened.assert_not_called()
        self.assertFalse(self.settings)
        self.window.active_view.return_value = self.view
        self.listener.on_activated(self.view)
        self.pending.pop()()
        self.setup.pop()()
        self.opened.assert_called_once()


class SessionRestore(unittest.TestCase):
    def setUp(self):
        import tempfile

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "main.ipynb"
        self.book = document.new_notebook()
        self.book["cells"][0].update(source="answer = 42", execution_count=25)
        self.path.write_text(document.json.dumps(self.book))
        self.settings = {"subl_book": True, "subl_book_path": str(self.path)}
        v = self.view = Mock()
        v.file_name.return_value = None
        v.name.return_value = self.path.name
        v.settings.return_value = self.settings
        v.is_loading.return_value = False
        v.substr.return_value = "\u2063\nanswer = 42\n"
        patcher = patch.multiple(document, RECOVERY=self.root, BOOKS={})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_existing_scratch_rebinds_once_with_execution_count(self):
        with patch.object(document.Notebook, "init", autospec=True) as init:
            document.restore_book(self.view)
            doc = init.call_args.args[0]
            self.assertIs(doc.view, self.view)
            self.assertEqual(doc.model.book["cells"][0]["execution_count"], 25)
            self.assertEqual(doc.saved, doc.revision)
            document.BOOKS[self.view.id()] = doc
            events.SublBookEvents().on_activated(self.view)
            init.assert_called_once_with(doc, restored=True)

    def test_draft_takes_precedence_over_disk(self):
        draft = self.root / "draft.json"
        self.settings["subl_book_recovery"] = draft.name
        self.book["cells"][0]["source"] = "unsaved"
        draft.write_text(document.json.dumps(dict(
            path=str(self.path), book=self.book, digest="original"
        )))
        self.view.substr.return_value = "\u2063\nunsaved\n"
        with patch.object(document.Notebook, "init", autospec=True) as init:
            document.restore_book(self.view)
            doc = init.call_args.args[0]
            self.assertEqual(doc.recovery, draft)
            self.assertEqual(doc.digest, "original")
            self.assertNotEqual(doc.saved, doc.revision)

    def test_conflict_leaves_session_text_untouched(self):
        self.view.substr.return_value = "unmatched edits"
        with patch.object(document.Notebook, "init") as init:
            document.restore_book(self.view)
            init.assert_not_called()
        self.view.run_command.assert_not_called()
        self.view.set_status.assert_called_once()
