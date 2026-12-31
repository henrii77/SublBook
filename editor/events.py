"""Sublime input guards and view lifecycle."""

import sublime
import sublime_plugin

from ..core.runtime import BOOKS, COMMAND, COMPARISON, pref
from ..kernel.environment import ensure
from .document import open_book, restore_book
from .keyboard import route_command, vintage_editing, vintage_enabled


def selected_tab(v, window, path):
    """A Goto Anything preview can outlive its tab and lose its transient flag."""
    if (
        not v.is_valid()
        or v.window() != window
        or v.file_name() != path
        or v.is_loading()
        or v.is_dirty()
        or window.active_view() != v
        or v.settings().get("is_widget")
        or v.settings().get("subl_book_opened")
    ):
        return False
    sheet = v.sheet()
    group, index = window.get_view_index(v)
    return (
        group >= 0
        and index >= 0
        and sheet is not None
        and not sheet.is_transient()
        # An existing tab can also be serving as a preview.
        and window.transient_view_in_group(group) is None
    )


class SublBookEvents(sublime_plugin.EventListener):
    def on_load(self, v):
        self.auto(v)

    def on_post_save(self, v):
        # A new untitled buffer may have just acquired its .ipynb extension.
        self.auto(v)

    def on_activated(self, v):
        self.auto(v)
        self.hide_vintage_status(v)

    def hide_vintage_status(self, v):
        # Vintage writes its own status after selection and focus events.
        if v.id() not in BOOKS:
            return

        def clear():
            if v.is_valid() and v.id() in BOOKS and not vintage_editing(v):
                v.erase_status("mode")

        if not vintage_editing(v):
            sublime.set_timeout(clear)

    def auto(self, v):
        if not v.file_name():
            restore_book(v)
            return
        if COMPARISON:
            return
        path = v.file_name()
        if not path or not path.lower().endswith(".ipynb") or not pref("open_ipynb", True):
            return
        window = v.window()
        # Ignore preview loads entirely. Accepting a result activates the
        # promoted tab and runs auto() again.
        if not window or not selected_tab(v, window, path):
            return

        def open_selected():
            # First-time environment setup can finish long after focus changes.
            if not selected_tab(v, window, path):
                return
            v.settings().set("subl_book_opened", True)
            open_book(window, path, v)

        def load():
            if selected_tab(v, window, path):
                ensure(open_selected)

        sublime.set_timeout(load, 125)

    def on_query_context(self, v, key, operator, operand, match_all):
        if not key.startswith(COMMAND + "_"):
            return
        key = key[len(COMMAND) + 1 :]
        if key not in ("vintage", "vintage_insert", "vintage_nav", "nav", "notebook"):
            return
        if v.id() not in BOOKS:
            return False
        if key == "notebook":
            return True
        if key in ("nav", "vintage_nav"):
            nav = bool(v.settings().get("subl_book_command"))
            return nav and (key == "nav" or vintage_enabled())
        if not vintage_editing(v):
            return False
        normal = bool(v.settings().get("command_mode"))
        return normal if key == "vintage" else not normal

    def on_selection_modified(self, v):
        self.hide_vintage_status(v)
        d = BOOKS.get(v.id())
        if d and not d.muting and hasattr(d, "active_cell"):
            d.movement.selection_changed()

    def on_post_text_command(self, v, command, args):
        doc = BOOKS.get(v.id())
        if not doc:
            return
        doc.movement.finish()
        if command in ("undo", "redo", "soft_undo", "soft_redo"):
            doc.renderer.invalidate_annotations()
        elif command in ("unfold", "unfold_all", "fold"):
            doc.schedule()

    def on_text_command(self, v, command, args):
        doc = BOOKS.get(v.id())
        if doc and doc.motion.held is not None and not doc.muting:
            # Hit testing and edits need the current width immediately.
            doc.draw()
        if doc and not doc.invalid and not doc.muting:
            replacement = route_command(doc, COMMAND, command, args or {})
            if replacement:
                return replacement
        if doc and command in (
            "revert_hunk",
            "toggle_inline_diff",
            "show_at_center_diff",
            "show_diff_hunk",
        ):
            return (COMMAND, {"action": "noop"})
        if doc and command == "exit_insert_mode" and not vintage_editing(v):
            return (COMMAND, {"action": "noop"})
        if doc and command in (
            "save",
            "save_as",
            "save_file",
            "save_all",
            "prompt_save_as",
        ):
            return (
                COMMAND,
                {"action": "save_as" if command in ("save_as", "prompt_save_as") else "save"},
            )

    def on_window_command(self, w, command, args):
        v = w.active_view()
        doc = v and BOOKS.get(v.id())
        if doc and command in (
            "revert_hunk",
            "toggle_inline_diff",
            "show_at_center_diff",
            "show_diff_hunk",
        ):
            return (COMMAND + "_noop", {})
        if command == "save_all":
            for d in list(BOOKS.values()):
                if d.view.window() == w and d.saved != d.revision:
                    d.action("save")
        if not doc:
            return
        if command in ("save", "save_as", "prompt_save_as"):
            sublime.set_timeout(lambda: doc.action("save" if command == "save" else "save_as"))
            return (COMMAND + "_noop", {})
        if command in ("close", "close_file") and doc.revision != doc.saved:
            decision = sublime.yes_no_cancel_dialog(
                "Save changes to this notebook?", "Save", "Discard", "SublBook"
            )
            if decision == sublime.DIALOG_NO:
                doc.saved = doc.revision
                doc.backup()
                return
            if decision == sublime.DIALOG_YES:
                doc.closing = bool(doc.path)
                sublime.set_timeout(lambda: doc.action("save"))
            return (COMMAND + "_noop", {})

    def on_pre_close(self, v):
        doc = BOOKS.get(v.id())
        if doc:
            doc.motion.release()
            doc.renderer.wrap_width.restore()
            doc.backup()

    def on_close(self, v):
        doc = BOOKS.pop(v.id(), None)
        if doc:
            if hasattr(doc, "changes") and doc.changes.is_attached():
                doc.changes.detach()
            doc.session.worker.close()
