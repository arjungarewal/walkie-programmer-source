"""The rules behind the Windows screens (walkie_programmer/ui/logic.py): the same cases as the Android logic tests."""
from walkie_programmer.ui import logic, texts


def rows(used, count=16):
    return [{"number": n, "empty": n not in used} for n in range(1, count + 1)]


def test_range_text_and_and_text():
    assert logic.range_text([]) == "-" and logic.range_text([7]) == "7"
    assert logic.range_text([3, 1, 2]) == "1–3"
    assert logic.range_text([1, 3, 5]) == "1, 3, 5"
    assert logic.range_text([1, 3, 5, 7, 9, 11, 13, 15]) == "1, 3, 5, 7, 9, 11 and 2 more"
    assert logic.and_text([7, 5]) == "5 and 7" and logic.and_text([1, 2, 3]) == "1–3"


def test_mhz_to_hz_and_split_sentence():
    assert logic.mhz_to_hz(" 446.00625 ") == 446_006_250 and logic.mhz_to_hz("abc") is None and logic.mhz_to_hz("nan") is None
    assert logic.split_sentence("The radio isn't answering. Check the cable. Then retry.") == (
        "The radio isn't answering.", "Check the cable. Then retry.")
    assert logic.split_sentence("One sentence only") == ("One sentence only", "")


def test_reading_view_steps_never_go_back():
    v = logic.ReadingView()
    v = logic.next_reading_view(v, 0, 0, "Looking for the radio: BF-888S family")
    assert v.step == 0 and v.searching and v.identify_line == "Looking for the radio: BF-888S family"
    v = logic.next_reading_view(v, 0, 0, "Found a BF-888SD.")
    assert v.found == "BF-888SD" and v.step == 1 and not v.searching and v.identify_line == texts.STEP_IDENTIFY
    v = logic.next_reading_view(v, 0, 0, "Looking for the radio: late")
    assert v.step == 1                                   # a late search report does not move the step back
    v = logic.next_reading_view(v, 10, 50, "Read channels · block 10 of 50")
    assert v.step == 1 and v.read_line == "Read channels · block 10 of 50" and v.fraction == 0.2
    v = logic.next_reading_view(v, 5, 50, "Cloning from radio")       # a CHIRP driver's own text is not shown
    assert v.read_line == texts.STEP_READ and v.step == 1
    v = logic.next_reading_view(v, 50, 50, "Read channels · block 50 of 50")
    assert v.step == 2 and v.fraction == 1.0


def test_write_view_steps_blocks_and_cancel():
    v = logic.WriteView()
    assert logic.write_cancel_visible(v)
    v = logic.next_write_view(v, 0, 0, "Looking for the radio")
    assert v.step == 0
    v = logic.next_write_view(v, 0, 0, "Step 1 of 3: backing up")
    v = logic.next_write_view(v, 3, 50, "Read channels · block 3 of 50")
    assert v.step == 1 and v.block == "block 3 of 50" and logic.write_cancel_visible(v)
    assert logic.write_step_line(v, 1) == "Step 1 of 3: backing up · block 3 of 50" and logic.write_step_line(v, 2) == texts.WRITE_STEPS[1]
    v = logic.next_write_view(v, 1, 48, "Write channels · block 1 of 48")       # the step report was skipped
    assert v.step == 2 and not logic.write_cancel_visible(v)
    v = logic.next_write_view(v, 0, 0, "Step 1 of 3: backing up")               # never back
    assert v.step == 2
    v = logic.next_write_view(v, 0, 0, "Step 3 of 3: verifying")
    assert v.step == 3 and v.block == "" and v.fraction == 0.0
    assert logic.previous_backup([{"kind": "read", "path": "a"}, {"kind": "before-write", "path": "b"}])["path"] == "b"
    assert logic.previous_backup([{"kind": "read"}]) is None


def test_error_buttons():
    assert logic.error_buttons("not_answering", True, True) == [texts.TRY_AGAIN, texts.CHOOSE_MODEL, texts.CLOSE]
    assert logic.error_buttons("not_answering", False, True) == [texts.CHOOSE_MODEL, texts.CLOSE]
    assert logic.error_buttons("upload_refused", True, True) == [texts.CHOOSE_MODEL, texts.TRY_AGAIN, texts.CLOSE]
    assert logic.error_buttons("file_model_unknown", True, True) == [texts.CHOOSE_MODEL, texts.CLOSE]
    assert logic.error_buttons("cable_error", True, False) == [texts.TRY_AGAIN, texts.CLOSE]
    assert logic.error_buttons("wrong_radio", True, True) == [texts.CLOSE]


def test_which_radio_title_and_edits_question():
    read = {"model": "CHIRP: Baofeng UV-5R", "candidates": [], "source": ""}
    assert logic.which_radio_title(read) == "This is a Baofeng UV-5R. Name it"
    known = {**read, "candidates": [{"id": "a", "state": "edited"}, {"id": "b", "state": "clean"}]}
    assert logic.which_radio_title(known) == "This is a Baofeng UV-5R. Which one?"
    assert not logic.open_replaces_edits(known, "a")                       # a read never replaces edits
    opened = {**known, "source": r"file:C:\x\mine.img"}
    assert logic.which_radio_title(opened) == "Open mine.img as which radio?"
    assert logic.open_replaces_edits(opened, "a") and not logic.open_replaces_edits(opened, "b")
    assert logic.which_radio_title({**read, "source": "file:new.bin"}) == "Open new.bin as a new radio. Name it"
    assert logic.initial_model(["a", "b"], "b") == "b" and logic.initial_model(["a"], "z") == "a" and logic.initial_model([], "z") == ""


def test_model_groups_filter_and_no_repeats():
    models = {"auto": "Auto-detect", "native": ["BF-888SD", "M-13 Pro"], "lab": ["Lab: mine"],
              "vendors": {"baofeng": ["CHIRP: Baofeng UV-5R", "BF-888SD"], "Abbree": ["CHIRP: Abbree AR-63"]}}
    groups = logic.model_groups(models, "")
    assert [g[0] for g in groups] == [texts.GROUP_NATIVE, texts.GROUP_LAB, "Abbree", "baofeng"]
    assert groups[3][1] == ["CHIRP: Baofeng UV-5R"]                         # BF-888SD is already under our drivers
    assert logic.model_groups(models, "abbree") == [("Abbree", ["CHIRP: Abbree AR-63"])]
    assert logic.model_groups(models, "uv-5r") == [("baofeng", ["CHIRP: Baofeng UV-5R"])]
    assert logic.model_groups(models, "nothing") == []


def test_select_actions():
    off = logic.select_actions(False, 0, 16, False)
    assert [(a.id, a.enabled) for a in off] == [("select", True), ("bulk_all", True)]
    assert not logic.select_actions(False, 0, 0, False)[1].enabled and not logic.select_actions(False, 0, 16, True)[1].enabled
    on = logic.select_actions(True, 3, 16, False)
    assert [a.label for a in on] == ["Edit (first)", "Bulk edit (3)", "Move (3)", "Clear (3)", "Done"] and all(a.enabled for a in on)
    none = logic.select_actions(True, 0, 16, False)
    assert [a.enabled for a in none] == [False, False, False, False, True]
    busy = logic.select_actions(True, 2, 16, True)
    assert [a.enabled for a in busy] == [True, False, False, False, True]


def test_field_for_and_backup_delete():
    assert logic.field_for("channel 2: RX 146.52 MHz is outside this radio's range") == "rx"
    assert logic.field_for("channel 2: TX 500 MHz is outside") == "tx"
    assert logic.field_for("Tone must be like 67.0 or D023N") == "tone" and logic.field_for("something else") == "other"
    page = {"state": "clean", "backups": [{"path": "new"}, {"path": "old"}]}
    assert logic.backup_delete(page, "new") == "newest_of_clean" and logic.backup_delete(page, "old") == "normal"
    assert logic.backup_delete({**page, "state": "edited"}, "new") == "normal"
    assert logic.backup_delete({"state": "clean", "backups": [{"path": "new"}]}, "new") == "only"


def test_move_plan_and_confirm_text():
    r = rows({1, 2, 3, 11, 12})
    plan = logic.move_plan([11, 12], 2, r, 16)
    assert plan.numbers == (11, 12) and plan.destinations == [2, 3] and plan.overwrites == (2, 3) and plan.needs_confirm
    assert logic.move_confirm_text(plan, []) == ("Move channels 11–12 to 2–3? Channels 2 and 3 are replaced. "
                                                 "Nothing changes on the radio until you write it.")
    free = logic.move_plan([11], 5, r, 16)
    assert not free.needs_confirm and logic.move_question([11], [5]) == "Move channel 11 to 5?"
    out = logic.move_plan([11, 12], 16, r, 16)
    assert out.left_out == (12,) and logic.move_confirm_text(out, ["Channel 12 is left out."]).startswith(
        "Move channels 11–12 to 16–17? Channel 12 is left out.")
    assert logic.move_plan([5, 6], 1, r, 16) is None                         # empty rows are never moved
    assert logic.move_plan([1, 2], 2, r, 16).overwrites == (3,)              # the block's own slots are not "replaced"


def test_drag_plan():
    r = rows({1, 2, 3, 11, 12})
    assert logic.drag_plan(set(), 11, 5, r, 16).destinations == [5]          # one row moves alone
    assert logic.drag_plan(set(), 11, 11, r, 16) is None and logic.drag_plan(set(), 5, 1, r, 16) is None
    block = logic.drag_plan({11, 12}, 12, 6, r, 16)                          # a selected row moves the selection
    assert block.numbers == (11, 12) and block.destinations == [5, 6]
    assert logic.drag_plan({1, 2}, 11, 4, r, 16).numbers == (11,)            # a row outside the selection moves alone
    assert logic.drag_plan({11, 12}, 11, 16, r, 16) is None                  # would push channel 12 off the end
    assert logic.drag_plan(set(), 11, 2, r, 16).overwrites == (2,)


def test_copy_sentences():
    assert logic.copy_count([], 16) == 16 and logic.copy_count([2, 3], 16) == 2
    assert logic.has_image({"state": "clean"}) and not logic.has_image({"state": "no-backup"})
    assert logic.default_start(23, 1000) == 23 and logic.default_start(17, 16) == 1
    assert logic.copy_lands(0, None, None, "B") == texts.COPY_NOTHING
    assert logic.copy_lands(1, 4, 4, "B") == "1 channel goes to channel 4 of B."
    assert logic.copy_lands(16, 23, 38, "B") == "16 channels go to channels 23–38 of B."
    assert logic.copy_overwrites([5]) == "Overwrites channel 5." and logic.copy_overwrites([5, 6, 7]) == "Overwrites channels 5–7."
    assert logic.copy_confirm([5, 6], "B").startswith("Copying overwrites channels 5–6 of B.")


def test_texts_have_no_ellipsis_and_say_pc():
    values = [v for k, v in vars(texts).items() if isinstance(v, str) and not k.startswith("_")]
    assert values and not any(v.rstrip().endswith(("...", "…")) for v in values)
    assert "this PC" in texts.delete_text("A", True) and "phone" not in " ".join(values).lower()
    assert texts.model_line("CHIRP: Baofeng UV-5R", 1) == "Baofeng UV-5R · 1 channel"
    assert texts.plan_land_line({"number": 3, "row": {"name": "Base", "rx": "446.00625", "tx_tone": ""},
                                 "was": {"empty": False, "rx": "430.12500", "tx_tone": "67.0"}}) == "3  Base  446.00625  -  (was 430.12500 67.0)"


def test_unique_labels_never_repeat_and_initial_choice_is_never_new_radio():
    radios = [{"id": "a", "name": "Handheld", "model": "BF-888SD"}, {"id": "b", "name": "Handheld", "model": "CHIRP: Baofeng UV-5R"},
              {"id": "c", "name": "Car", "model": "BF-888SD"}, {"id": "d", "name": "Handheld", "model": "BF-888SD"}]
    assert logic.unique_labels(radios) == ["Handheld (BF-888SD) #1", "Handheld (Baofeng UV-5R)", "Car", "Handheld (BF-888SD) #2"]
    assert logic.unique_labels([{"name": "Plan"}, {"name": "Plan"}]) == ["Plan #1", "Plan #2"] and logic.unique_labels([]) == []
    differ, same = {"id": "x", "hint": "3 channels differ from this read"}, {"id": "y", "hint": "same channels as this read"}
    assert logic.initial_choice([differ, same]) == "y"          # the one whose channels match
    assert logic.initial_choice([differ]) == "x"                # else the first radio, as on Android: never a new one
    assert logic.initial_choice([same, {**same, "id": "z"}]) == "y" and logic.initial_choice([]) == ""
