import importlib
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]


class Keyboard(unittest.TestCase):
    def setUp(self):
        prefs = {"ignored_packages": []}
        self.ignored = prefs["ignored_packages"]
        modules = patch.dict(
            sys.modules, {"sublime": Mock(load_settings=lambda _: prefs)}
        )
        modules.start()
        self.addCleanup(modules.stop)
        self.keyboard = importlib.import_module("editor.keyboard")
        self.view = Mock()
        self.settings = {"subl_book_command": False}
        self.view.settings.return_value = self.settings
        self.doc = SimpleNamespace(view=self.view)
        sys.modules["Vintage.vintage"] = Mock()

    def test_cut_does_not_capture_cell_separator(self):
        from core.notebook import Model, blank

        self.doc.model = Model({"nbformat": 4, "cells": [dict(blank(), source="abcde")]})
        region = Mock(b=7)
        region.begin.side_effect = region.end.side_effect = lambda: region.b
        region.empty.return_value = True
        self.view.sel.return_value = [region]
        self.view.line.return_value.end.return_value = 7
        self.keyboard.cut_characters(self.doc, True, {})
        self.view.run_command.assert_not_called()
        region.b = 6
        self.keyboard.cut_characters(self.doc, True, {"register": "a"})
        self.view.run_command.assert_called_once_with("vi_right_delete", {"register": "a"})

    def test_linewise_paste_keeps_last_newline_outside_source(self):
        from core.notebook import Model, blank

        model = Model({"nbformat": 4, "cells": [blank(), dict(blank(), source="abc"), blank()]})
        body = model.compose(model.keys())
        self.doc.model = model
        key, _, start, end = model.parts[1]
        vintage = sys.modules["Vintage.vintage"]
        vintage.g_input_state.register = "a"
        vintage.g_input_state.prefix_repeat_digits = [2]
        vintage.digits_to_number.return_value = 2
        vintage.get_register.return_value = "xyz\n"
        self.view.has_non_empty_selection_region.return_value = False
        text = self.keyboard.linewise_paste(self.view, {})
        vintage.get_register.assert_called_once_with(self.view, "a")
        self.assertEqual(text, "xyz\nxyz\n")
        self.assertEqual(vintage.g_input_state.prefix_repeat_digits, [])

        selection = MagicMock()
        selection.__iter__.return_value = [Mock(b=start)]
        self.view.sel.return_value = selection
        self.view.line.return_value.end.return_value = end
        self.view.insert.return_value = len(text)
        self.keyboard.paste_lines(self.doc, None, text)
        _, point, value = self.view.insert.call_args.args
        self.assertTrue(model.edit_source(point, point, value, len(body) + len(value)))
        self.assertEqual(model.cells[key]["source"], "abc\nxyz\nxyz")
        self.assertEqual(model.compose(model.keys()), body[:point] + value + body[point:])

    def test_linewise_paste_fills_empty_final_cell(self):
        from core.notebook import Model, blank

        model = Model({"nbformat": 4, "cells": [dict(blank(), source="import numpy"), blank()]})
        body = model.compose(model.keys())
        self.doc.model = model
        key, _, start, end = model.parts[-1]
        selection = MagicMock()
        selection.__iter__.return_value = [Mock(b=start)]
        self.view.sel.return_value = selection
        self.view.line.return_value.end.return_value = end
        value = "from math import comb"
        self.view.insert.return_value = len(value)
        self.keyboard.paste_lines(self.doc, None, value + "\n")
        self.view.insert.assert_called_once_with(None, start, value)
        self.assertTrue(model.edit_source(start, end, value, len(body) + len(value)))
        self.assertEqual(model.cells[key]["source"], value)
        self.assertEqual(model.compose(model.keys()), body[:-1] + value + "\n")

    def test_character_paste_leaves_vintage_prefix_intact(self):
        self.view.has_non_empty_selection_region.return_value = False
        vintage = sys.modules["Vintage.vintage"]
        vintage.get_register.return_value = "x"
        vintage.g_input_state.prefix_repeat_digits = [3]
        self.assertIsNone(self.keyboard.linewise_paste(self.view, {}))
        self.assertEqual(vintage.g_input_state.prefix_repeat_digits, [3])

    def test_arrow_keys_work_with_or_without_vintage(self):
        for enabled in (True, False):
            self.ignored[:] = [] if enabled else ["Vintage"]
            args = {"by": "lines", "forward": True, "extend": True}
            result = self.keyboard.route_command(self.doc, "subl_book", "move", args)
            self.assertEqual(result, ("subl_book_move_rows", {"delta": 1, "extend": True}))
        self.settings["subl_book_command"] = True
        self.assertIsNone(self.keyboard.route_command(self.doc, "subl_book", "move", args))

    def test_half_page_uses_display_rows_and_consumes_count(self):
        self.settings["command_mode"] = True
        self.doc.movement = Mock()
        self.view.viewport_extent.return_value = (900, 600)
        self.view.line_height.return_value = 20
        self.view.has_non_empty_selection_region.return_value = False
        vintage = sys.modules["Vintage.vintage"]
        vintage.digits_to_number.return_value = 3
        vintage.g_input_state.prefix_repeat_digits = [3]
        for expected in (-3, -15):
            command, args = self.keyboard.route_command(
                self.doc, "subl_book", "vi_scroll_lines", {"forward": False}
            )
            self.assertEqual(command, "subl_book_move_rows")
            self.assertEqual(args, {"delta": expected, "extend": False, "reveal": False})
            self.doc.movement.begin.assert_called_with(keep_viewport=True)

    def test_automatic_switch_in_open_cell(self):
        self.ignored.append("Vintage")
        self.keyboard.sync_keyboard(self.doc)
        self.assertFalse(self.keyboard.vintage_editing(self.view))
        self.view.set_status.assert_called_with("subl_book.mode", "Editing cell")
        self.ignored.clear()
        self.keyboard.sync_keyboard(self.doc)
        self.assertTrue(self.keyboard.vintage_editing(self.view))
        self.view.run_command.assert_called_with("enter_insert_mode")
        self.view.reset_mock()
        self.keyboard.sync_keyboard(self.doc)
        self.view.run_command.assert_not_called()  # Preserve normal mode on subsequent checks.
        del sys.modules["Vintage.vintage"]
        self.keyboard.sync_keyboard(self.doc)
        self.assertFalse(self.keyboard.vintage_editing(self.view))
        self.view.set_status.assert_called_with("subl_book.mode", "Editing cell")

    def test_navigation_is_independent_of_vintage(self):
        self.settings["subl_book_command"] = True
        for ignored in ([], ["Vintage"]):
            self.ignored[:] = ignored
            self.keyboard.sync_keyboard(self.doc)
            self.assertFalse(self.keyboard.vintage_editing(self.view))
            self.view.set_status.assert_called_with("subl_book.mode", "Cell navigation")

    def test_jumps_target_cell_lines_without_buffer_moves(self):
        from core.notebook import Model, blank

        model = Model(
            {
                "nbformat": 4,
                "cells": [blank(), dict(blank(), source="one\ntwo\nthree"), blank()],
            }
        )
        body = model.compose(model.keys())
        key, _, start, end = model.parts[1]
        self.doc.model = model
        self.view.rowcol.side_effect = lambda pt: (body.count("\n", 0, pt), 0)
        self.view.text_point.side_effect = lambda row, col: sum(
            map(len, body.splitlines(keepends=True)[:row])
        )
        jump = self.keyboard.selection.line_target
        region = patch.object(self.keyboard.selection, "R", lambda a, b: (a, b))
        region.start()
        self.addCleanup(region.stop)
        for args, target in [
            ({"ending": "bof"}, start),
            ({"ending": "eof"}, end),
            ({"explicit_repeat": True, "repeat": 2}, start + 4),
            ({"explicit_repeat": True, "repeat": 99}, start + 8),
        ]:
            result = jump(self.view, SimpleNamespace(a=start + 1), start, end, extend=True, **args)
            self.assertEqual(result, (start + 1, target))
        self.view.run_command.assert_not_called()
        self.view.show.assert_not_called()

    def test_no_keyboard_presets(self):
        commands = json.loads((ROOT / "Default.sublime-commands").read_text())
        self.assertNotIn("subl_book_preset", {c["command"] for c in commands})
        self.assertNotIn('"keyboard"', (ROOT / "SublBook.sublime-settings").read_text())

    def test_vintage_navigation_bindings(self):
        bindings = json.loads((ROOT / "Default.sublime-keymap").read_text())
        nav = {
            tuple(binding["keys"]): binding
            for binding in bindings
            if {"key": "subl_book_vintage_nav"} in binding.get("context", [])
        }
        for keys, action in [(("g", "g"), "first"), (("G",), "last")]:
            self.assertEqual(nav[keys]["command"], "subl_book")
            self.assertEqual(nav[keys]["args"], {"action": action})
        self.assertEqual(nav["ctrl+w", "q"]["command"], "close_pane")
        split = nav["ctrl+w", "v"]
        self.assertEqual(split["command"], "set_layout")
        self.assertEqual(split["args"]["cells"], [[0, 0, 1, 1], [1, 0, 2, 1]])
