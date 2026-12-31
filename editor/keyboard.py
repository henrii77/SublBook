"""Translate native and Vintage input into notebook movement and safe edits."""

import sys

import sublime

from . import selection


def vintage_enabled():
    # Vintage may still be loading or unloading after a preferences change.
    return "Vintage.vintage" in sys.modules and "Vintage" not in sublime.load_settings(
        "Preferences.sublime-settings"
    ).get("ignored_packages", [])


def vintage_editing(view):
    return not view.settings().get("subl_book_command") and vintage_enabled()


def sync_keyboard(doc, *, force=False):
    """Keep open cells in their current notebook mode when Vintage changes."""
    enabled = vintage_enabled()
    if not force and getattr(doc, "vintage_enabled", None) == enabled:
        return
    doc.vintage_enabled = enabled
    view = doc.view
    nav = view.settings().get("subl_book_command")
    if enabled and not nav:
        view.erase_status("subl_book.mode")
        view.run_command("enter_insert_mode")
    else:
        view.run_command("unmark_undo_groups_for_gluing")
        view.erase_status("mode")
        view.set_status("subl_book.mode", "Cell navigation" if nav else "Editing cell")


def consume_count(vintage, default):
    # Only consume prefixes when taking over from ViPrefixableCommand.
    state = vintage.g_input_state
    repeat = default
    if state.prefix_repeat_digits:
        repeat = vintage.digits_to_number(state.prefix_repeat_digits)
        state.prefix_repeat_digits = []
    state.register = None
    return int(repeat)


def linewise_paste(view, args):
    """Read whole lines before Vintage advances the caret for p or P."""
    if view.has_non_empty_selection_region():
        return None
    vintage = sys.modules["Vintage.vintage"]
    state = vintage.g_input_state
    register = state.register or args.get("register", '"')
    text = vintage.get_register(view, register)
    if not text or not text.endswith("\n"):
        return None
    return text * consume_count(vintage, args.get("repeat", 1))


def paste_lines(doc, edit, text, forward=True):
    view = doc.view
    targets = []
    for region in view.sel():
        point = region.b
        _, _, start, end = doc.model.parts[doc.model.locate(point)]
        if not region.empty() or not start <= point <= end:
            return
        line = view.line(point)
        targets.append((line.end() if forward else line.begin(), start == end))

    # Insert before the existing newline, which may be a cell separator.
    # An empty cell already has a blank line available for the paste.
    lines = text[:-1]
    offset = 0
    carets = []
    for point, empty in targets:
        value = lines if empty else ("\n" + lines if forward else text)
        carets.append(sublime.Region(point + offset + int(forward and not empty)))
        offset += view.insert(edit, point + offset, value)
    view.sel().clear()
    view.sel().add_all(carets)


def cut_characters(doc, forward, args):
    view = doc.view
    if not selection.editable(doc.model, view.sel(), 1 if forward else -1):
        return
    # Validate the implicit character before Vintage writes its registers.
    for region in view.sel():
        if region.empty():
            line = view.line(region.b)
            if region.b == (line.end() if forward else line.begin()):
                return
    view.run_command("vi_right_delete" if forward else "vi_left_delete", args)


EDIT_COMMANDS = {
    "copy",
    "cut",
    "paste",
    "paste_and_indent",
    "insert",
    "insert_snippet",
    "left_delete",
    "right_delete",
    "vi_paste_right",
    "vi_paste_left",
}


def route_command(doc, prefix, command, args):
    """Translate editor commands without changing the user's key bindings."""
    view = doc.view
    if command == "select_all":
        return prefix, {"action": "select_cell_source"}
    if command in EDIT_COMMANDS:
        direction = {"left_delete": -1, "right_delete": 1}.get(command, 0)
        if not selection.editable(doc.model, view.sel(), direction):
            if command == "copy":
                selection.copy_source(doc)
            elif not direction:
                sublime.status_message("SublBook • Edit within a cell or use cell controls.")
            return prefix, {"action": "noop"}
    if view.settings().get("subl_book_command"):
        return
    if command == "move" and args.get("by") == "lines":
        return prefix + "_move_rows", {
            "delta": 1 if args.get("forward") else -1,
            "extend": args.get("extend", False),
        }
    if (
        command == "cut"
        and view.settings().get("copy_with_empty_selection", True)
        and not view.has_non_empty_selection_region()
    ):
        # Only intervene when a full line includes a cell separator.
        ranges = selection.cut_lines(doc)
        if ranges == []:
            return prefix, {"action": "noop"}
        if ranges:
            doc.movement.replace(ranges)
    if command in ("move", "move_to"):
        doc.movement.begin()
    if not view.settings().get("command_mode") or not vintage_editing(view):
        return
    if command in ("vi_paste_right", "vi_paste_left"):
        text = linewise_paste(view, args)
        if text:
            return prefix + "_vintage_paste", {"text": text, "forward": command == "vi_paste_right"}
    if command == "vi_scroll_lines":
        half_page = max(1, round(view.viewport_extent()[1] / (2 * view.line_height())))
        count = consume_count(sys.modules["Vintage.vintage"], args.get("repeat") or half_page)
        doc.movement.begin(keep_viewport=True)
        return prefix + "_move_rows", {
            "delta": count if args.get("forward", True) else -count,
            "extend": view.has_non_empty_selection_region(),
            "reveal": False,
        }
    if command not in ("set_motion", "set_action_motion", "set_action"):
        return

    # Vintage runs nested commands before the selection listener fires.
    # Preserve its counts, direction and character arguments.
    doc.movement.begin(keep_viewport=args.get("motion") == "vi_goto_line")
    updated = dict(args)
    if args.get("motion") and args["motion"] != prefix + "_vintage_motion":
        updated["motion_args"] = dict(args.get("motion_args") or {}, inner=args["motion"])
        updated["motion"] = prefix + "_vintage_motion"
    action = args.get("action")
    if action == "vi_delete":
        updated["action"] = prefix + "_vintage_delete"
    elif action in ("vi_right_delete", "vi_left_delete"):
        updated["action"] = prefix + "_vintage_cut"
        updated["action_args"] = dict(
            args.get("action_args") or {}, forward=action == "vi_right_delete"
        )
    if updated != args:
        return command, updated
