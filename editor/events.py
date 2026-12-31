"""Sublime input guards and view lifecycle."""

import sublime
import sublime_plugin

from ..core.runtime import BOOKS, COMMAND, COMPARISON, pref
from ..kernel.environment import ensure
from .document import open_book, restore_book
from .keyboard import linewise_paste, vintage_editing, vintage_enabled
from .selection import constrain_motion

R = sublime.Region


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
            if getattr(d, "motion_cell", None) and not d.invalid:
                constrain_motion(d, d.motion_cell)
            # The anchor stays in the starting cell even on a backwards drag.
            if len(v.sel()) == 1 and not d.invalid and not v.sel()[0].empty():
                region = v.sel()[0]
                a, b = d.model.clamp_selection(region.a, region.b)
                if (a, b) != (region.a, region.b):
                    v.sel().clear()
                    v.sel().add(R(a, b))
            # Skip cell padding during single-caret navigation.
            if len(v.sel()) == 1 and v.sel()[0].empty() and not d.invalid:
                pt = v.sel()[0].b
                prev = getattr(d, "last_caret", pt)
                d.last_caret = pt
                # Step across the non-editable spacer rows as one unit.
                parts = d.model.parts
                idx = d.model.locate(pt)
                key, _, start, end = parts[idx]
                if key in d.markdown_previews and v.is_read_only():
                    if pt != end + 1:
                        d.focus(key, scroll=False)
                        d.schedule()
                elif not start <= pt <= end:
                    if pt < start:
                        target = parts[idx - 1][3] if prev >= start and idx else start
                    else:
                        target = parts[idx + 1][2] if prev <= end and idx + 1 < len(parts) else end
                    d.last_caret = target
                    v.sel().clear()
                    v.sel().add(R(target))
                    d.schedule()
                    return
            if d.current() != d.active_cell:
                d.schedule()

    def on_post_text_command(self, v, command, args):
        doc = BOOKS.get(v.id())
        if not doc:
            return
        doc.motion_cell = None
        # Vintage scrolls explicitly for half-page jumps and calls show() for gg/G.
        if getattr(doc, "motion_viewport", None) is not None:
            v.set_viewport_position(doc.motion_viewport, False)
            doc.motion_viewport = None
        if command in ("undo", "redo", "soft_undo", "soft_redo"):
            doc.renderer.invalidate_annotations()
        elif command in ("unfold", "unfold_all", "fold"):
            doc.schedule()

    def on_text_command(self, v, command, args):
        doc = BOOKS.get(v.id())
        if doc and doc.motion.held is not None and not doc.muting:
            # Hit testing and edits need the current width immediately.
            doc.draw()
        if (
            doc
            and not doc.invalid
            and not doc.muting
            and v.settings().get("command_mode")
            and vintage_editing(v)
            and command not in ("drag_select", COMMAND, COMMAND + "_mode")
        ):
            doc.motion_cell = doc.current()
            if command == "vi_scroll_lines" or (
                command == "set_motion" and args and args.get("motion") == "vi_goto_line"
            ):
                doc.motion_viewport = v.viewport_position()
            if command == "vi_paste_right":
                text = linewise_paste(v, args or {})
                if text:
                    return COMMAND + "_vintage_paste", {"text": text}
            # Vintage runs nested commands before Sublime reports selection changes.
            # Keep repeat, direction and character arguments visible to Vintage.
            if command in ("set_motion", "set_action_motion", "set_action") and args:
                updated = dict(args)
                if args.get("motion") and args["motion"] != COMMAND + "_vintage_motion":
                    updated["motion_args"] = dict(args.get("motion_args") or {}, inner=args["motion"])
                    updated["motion"] = COMMAND + "_vintage_motion"
                if args.get("action") == "vi_delete":
                    updated["action"] = COMMAND + "_vintage_delete"
                elif command == "set_action_motion" and args.get("action") in (
                    "vi_right_delete", "vi_left_delete"
                ):
                    updated["action"] = COMMAND + "_vintage_cut"
                    updated["action_args"] = dict(
                        args.get("action_args") or {}, forward=args["action"] == "vi_right_delete"
                    )
                if updated != args:
                    return command, updated
        if doc and command == "select_all" and not doc.invalid and not doc.muting:
            return (COMMAND, {"action": "select_cell_source"})
        if doc and command in (
            "revert_hunk",
            "toggle_inline_diff",
            "show_at_center_diff",
            "show_diff_hunk",
        ):
            return (COMMAND, {"action": "noop"})
        if (
            doc
            and not doc.invalid
            and not doc.muting
            and command
            in (
                "copy",
                "cut",
                "paste",
                "paste_and_indent",
                "insert",
                "left_delete",
                "right_delete",
            )
        ):
            parts = doc.model.parts
            if any(not doc.model.contains(r.begin(), r.end()) for r in v.sel()):
                if command == "copy":
                    chunks = [
                        v.substr(R(max(r.begin(), start), min(r.end(), end)))
                        for r in v.sel()
                        for _, _, start, end in parts
                        if r.begin() <= end and start <= r.end()
                    ]
                    sublime.set_clipboard("\n\n".join(chunks))
                else:
                    sublime.status_message("SublBook • Edit within a cell or use cell controls.")
                return (COMMAND, {"action": "noop"})
        if doc and command in ("left_delete", "right_delete") and not doc.invalid:
            for selection in v.sel():
                if (
                    selection.empty()
                    and selection.b
                    == doc.model.parts[doc.model.locate(selection.b)][
                        2 if command == "left_delete" else 3
                    ]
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
