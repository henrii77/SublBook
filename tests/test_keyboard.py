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
        regions = MagicMock()
        self.view.sel.return_value = regions
        sys.modules["sublime"].Region = lambda a, b: (a, b)
        jump = importlib.import_module("editor.selection").goto_cell_line
        for args, target in [
            ({"ending": "bof"}, start),
            ({"ending": "eof"}, end),
            ({"explicit_repeat": True, "repeat": 2}, start + 4),
            ({"explicit_repeat": True, "repeat": 99}, start + 8),
        ]:
            regions.__iter__.return_value = iter([SimpleNamespace(a=start + 1)])
            jump(self.doc, key, extend=True, **args)
            regions.add_all.assert_called_with([(start + 1, target)])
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
