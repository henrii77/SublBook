"""Follow Sublime's built-in Vintage package, including runtime enable/disable."""

import sys

import sublime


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


def linewise_paste(view, args):
    """Handle p below the last source line before Vintage advances the caret."""
    if view.has_non_empty_selection_region():
        return None
    vintage = sys.modules["Vintage.vintage"]
    state = vintage.g_input_state
    register = state.register or args.get("register", '"')
    text = vintage.get_register(view, register)
    if not text or not text.endswith("\n"):
        return None
    # Vintage normally consumes these prefixes in ViPrefixableCommand.run_.
    repeat = args.get("repeat", 1)
    if state.prefix_repeat_digits:
        repeat = vintage.digits_to_number(state.prefix_repeat_digits)
        state.prefix_repeat_digits = []
    state.register = None
    return text * int(repeat)


def paste_lines(doc, edit, text):
    view = doc.view
    targets = []
    for region in view.sel():
        point = region.b
        _, _, start, end = doc.model.parts[doc.model.locate(point)]
        if not region.empty() or not start <= point <= end:
            return
        targets.append((view.line(point).end(), start == end))

    # Insert before the existing newline, which may be a cell separator.
    # An empty cell already has a blank line available for the paste.
    lines = text[:-1]
    offset = 0
    carets = []
    for point, empty in targets:
        value = lines if empty else "\n" + lines
        carets.append(sublime.Region(point + offset + (0 if empty else 1)))
        offset += view.insert(edit, point + offset, value)
    view.sel().clear()
    view.sel().add_all(carets)


def cut_characters(view, forward, args):
    # Validate the implicit character before Vintage writes its registers.
    for region in view.sel():
        if region.empty():
            line = view.line(region.b)
            if region.b == (line.end() if forward else line.begin()):
                return
    view.run_command("vi_right_delete" if forward else "vi_left_delete", args)
