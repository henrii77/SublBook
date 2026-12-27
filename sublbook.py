"""SublBook command registration. All per-view state lives in editor.document."""

import json
import os

import sublime
import sublime_plugin

from .core.runtime import BOOKS, COMMAND, COMPARISON, RECOVERY, SETTING, pref
from .editor.document import open_book
from .editor.events import SublBookEvents  # noqa: F401 - registered by Sublime
from .editor.projection import apply_edit
from .editor.selection import constrain_motion
from .kernel.environment import ensure
from .rendering.theme import apply_scheme


class SublBookRebuildCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        doc = BOOKS.get(self.view.id())
        if doc:
            doc.rebuild()

    def is_enabled(self):
        return self.view.id() in BOOKS


class SublBookReplaceCommand(sublime_plugin.TextCommand):
    def run(self, edit, body, start=0, stop=None):
        v = self.view
        doc = BOOKS.get(v.id())
        if not doc or not doc.muting:
            return
        apply_edit(doc, edit, body, start, stop)


class SublBookCommand(sublime_plugin.TextCommand):
    def run(self, edit, action):
        d = BOOKS.get(self.view.id())
        if d:
            d.action(action)

    def is_enabled(self, action):
        return self.view.id() in BOOKS


class SublBookVintageMotionCommand(sublime_plugin.TextCommand):
    def run(self, edit, inner, **args):
        doc = BOOKS.get(self.view.id())
        if not doc or doc.invalid:
            return
        key = getattr(doc, "motion_cell", None) or doc.current()
        vertical = inner == "move" and args.get("by") == "lines"
        previous = list(self.view.sel()) if vertical else None
        self.view.run_command(inner, args)
        constrain_motion(doc, key, previous)


class SublBookVintageDeleteCommand(sublime_plugin.TextCommand):
    def run(self, edit, **args):
        doc = BOOKS.get(self.view.id())
        if doc and not doc.invalid:
            # Linewise operators expand again after the motion, adding the
            # newline that separates the last source line from cell padding.
            constrain_motion(doc, getattr(doc, "motion_cell", None) or doc.current())
            self.view.run_command("vi_delete", args)


class SublBookHistoryCommand(sublime_plugin.WindowCommand):
    def run(self, redo=False):
        v = self.window.active_view()
        if not v or v.id() not in BOOKS or not v.settings().get("subl_book_command"):
            return
        # Undo must run outside a TextCommand edit group. Sublime restores
        # the region changes in the same transaction as the source.
        v.set_read_only(False)
        try:
            v.run_command("redo" if redo else "undo")
        finally:
            v.set_read_only(True)
        BOOKS[v.id()].schedule()


class SublBookOpenCommand(sublime_plugin.WindowCommand):
    def run(self, new=False, path=None, recover=False):
        if recover:
            files = sorted(RECOVERY.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
            files = [f for f in files if all(d.recovery != f for d in BOOKS.values())]
            if not files:
                sublime.status_message("SublBook • No closed drafts to recover")
                return
            labels = [
                json.loads(f.read_text(encoding="utf-8")).get("path") or "Untitled notebook"
                for f in files
            ]
            self.window.show_quick_panel(
                labels,
                lambda i: (
                    ensure(
                        lambda: open_book(
                            self.window,
                            labels[i] if os.path.isabs(labels[i]) else None,
                            backup=files[i],
                        )
                    )
                    if i >= 0
                    else None
                ),
            )
        elif new or path:
            ensure(lambda: open_book(self.window, path))
        else:
            sublime.open_dialog(
                lambda p: ensure(lambda: open_book(self.window, p)) if p else None,
                [("Notebook", ["ipynb"])],
            )


class SublBookPresetCommand(sublime_plugin.WindowCommand):
    def run(self, keyboard):
        s = sublime.load_settings(SETTING)
        s.set("keyboard", keyboard)
        sublime.save_settings(SETTING)
        for doc in BOOKS.values():
            doc.view.run_command(COMMAND + "_mode", {"nav": True})
        sublime.status_message("SublBook • " + keyboard.title() + " keys")


class SublBookNoopCommand(sublime_plugin.WindowCommand):
    def run(self):
        pass


class SublBookModeCommand(sublime_plugin.TextCommand):
    def run(self, edit, nav):
        v = self.view
        doc = BOOKS.get(v.id())
        if not doc:
            return
        vintage = pref("keyboard") == "vintage"
        if nav and v.is_auto_complete_visible():
            v.run_command("hide_auto_complete")
        if v.settings().get("command_mode"):
            # A pending Vintage operator must not carry over to the next cell.
            v.run_command("vi_cancel_current_action")
        v.settings().set("command_mode", False)
        v.settings().set("inverse_caret_state", False)
        v.settings().set("subl_book_command", nav)
        apply_scheme(v)
        if not nav:
            doc.edit_markdown(doc.current())
            doc.clear_marker()
        v.set_read_only(nav)
        if vintage and not nav:
            v.erase_status("subl_book.mode")
            v.run_command("enter_insert_mode")
        else:
            v.run_command("unmark_undo_groups_for_gluing")
            v.erase_status("mode")
            v.set_status("subl_book.mode", "Cell navigation" if nav else "Editing cell")
        doc.schedule()
        if nav and not doc.invalid:
            if v.has_non_empty_selection_region():
                doc.focus(doc.current())
            doc.align_cell()


# Sublime derives the command ID from the class name. The opt-in comparison
# package has its own command IDs, key contexts and settings.
if COMPARISON:
    for _name, _command in list(globals().items()):
        if _name.startswith("SublBook") and _name.endswith("Command"):
            _command.__name__ = _name.replace("SublBook", "SublBookNext", 1)


def plugin_unloaded():
    for doc in list(BOOKS.values()):
        if doc.view.is_valid():
            doc.renderer.clear()
            doc.view.reset_reference_document()
            doc.backup()
        if hasattr(doc, "changes") and doc.changes.is_attached():
            doc.changes.detach()
        doc.session.worker.close()
    BOOKS.clear()
