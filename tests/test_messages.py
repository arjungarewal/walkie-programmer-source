from walkie_programmer.core import messages


def test_formats_and_mismatch_wording():
    assert messages.fmt_time("2026-11-24T19:58:03") == "24 Nov 19:58"
    assert messages.fmt_date("2026-11-04T19:58:03") == "4 Nov"
    assert messages.fmt_time("not a date") == "not a date"
    assert messages.write_mismatch([3, 7], "24 Nov 18:11").startswith("2 channels read back differently: 3, 7.")
    assert messages.write_mismatch([3], "x").startswith("1 channel reads back differently: 3.")
    assert messages.write_mismatch([3], "x").endswith("The previous contents are in Backups (x).")
    assert "0x" not in messages.reading_block(12, 48) and messages.reading_block(12, 48) == "Read channels · block 12 of 48"
    assert messages.writing_block(2, 5) == "Write channels · block 2 of 5"


def test_step_and_radio_messages():
    assert messages.step(2, 3, "writing") == "Step 2 of 3: writing"
    assert messages.STEP_BACKING_UP == "backing up" and messages.STEP_WRITING == "writing" and messages.STEP_VERIFYING == "verifying"
    assert messages.found("BF-888SD") == "Found a BF-888SD."
    assert messages.not_answering("COM3").startswith("The radio isn't answering. The cable is fine (COM3), but nothing on it replied. Check:")
    assert messages.not_answering("").startswith("The radio isn't answering. The cable is fine, but nothing on it replied. Check:")
    assert messages.cable_error("open failed") == (
        "The cable stopped working during the search: open failed. Unplug it, plug it back in and press Read again.")
    assert messages.wrong_radio("UV-17Pro", "Kitchen", "BF-888SD") == (
        "The radio plugged in is a UV-17Pro, not Kitchen (BF-888SD). Plug in Kitchen and try again.")
    assert messages.not_responding_as("Kitchen", "BF-888SD") == (
        "The radio plugged in doesn't respond as Kitchen (BF-888SD). Plug in Kitchen and try again.")
    assert messages.read_banner("24 Nov 19:58") == "Read and backed up 24 Nov 19:58"
    assert messages.read_banner("24 Nov 19:58", "20 Nov") == "Read 24 Nov 19:58 · unchanged since 20 Nov"
    assert messages.write_ok("Kitchen") == "Verified: Kitchen now matches what you sent."
    assert messages.copied_in(5, "Kitchen") == "5 channels copied in. Press Write to Kitchen when the target radio is plugged in."
    assert messages.copied_in(1, "Kitchen") == "1 channel copied in. Press Write to Kitchen when the target radio is plugged in."
    assert messages.package_unreadable() == ("This file isn't a radio the app can read. Ask the sender to share it again from the app.")
    assert messages.received("Kitchen") == "Received Kitchen. It's in your radios now."
    assert messages.loaded_from("a.bin") == "Loaded from a.bin, not written."
    assert messages.usb_refused() == "USB access was refused. Unplug the cable, plug it back in and press Read again."


def test_no_chirp_prefix_in_sentences():
    from walkie_programmer import chirp_bridge
    m = "CHIRP: Baofeng UV-5R"
    assert messages.CHIRP_PREFIX == chirp_bridge.PREFIX
    assert messages.display_model(m) == "Baofeng UV-5R" and messages.display_model("BF-888SD") == "BF-888SD"
    assert messages.found(m) == "Found a Baofeng UV-5R."
    sentences = [messages.found(m), messages.stopped_answering(m), messages.not_responding_as("Shack", m),
                 messages.wrong_radio(m, "Shack", m), messages.wrong_radio_for_file(m, "Shack", m),
                 messages.no_chirp_format(m), messages.found_family(m, "Baofeng UV-5R family")]
    assert all("CHIRP: " not in s and "Baofeng UV-5R" in s for s in sentences)


def test_upload_refused_points_at_the_backup():
    assert messages.upload_refused("Image not supported.", "24 Nov 19:58") == (
        "The radio refused the upload: Image not supported. Check that the chosen model matches the radio, "
        "then try again. Your backup from 24 Nov 19:58 is kept.")


def test_move_notes_in_plain_words():
    assert messages.move_replaces(3) == "Channel 3 is replaced."
    assert messages.move_left_out(17, 16) == "Channel 17 has nowhere to go (this radio has 16 channels) and is left out."


def test_validation_messages():
    assert messages.tone_invalid() == "Tone must be like 67.0 or D023N."
    assert messages.freq_invalid("RX") == "RX must be a number like 446.00625."
    assert messages.freq_out_of_band("446.50000", 400, 480) == "446.50000 MHz is outside this radio's range 400–480 MHz."


def test_write_failure_messages():
    assert messages.written_not_verified("A", "t").startswith("Written to A, but the check read failed, so the radio was not verified.")
    assert messages.write_interrupted("A", "t").endswith("The previous contents are in Backups (t).")


def test_bluetooth_sentences_talk_about_bluetooth_not_the_cable():
    m = "CHIRP: Baofeng UV-5R Mini"
    check = "Check that the radio is on and Menu > Wireless CPS is set to ON, keep it within a metre or two, "
    sentences = {
        messages.bluetooth_unreachable("Bluetooth is off"):
            "Couldn't reach the radio over Bluetooth (Bluetooth is off). On the radio open Menu > Wireless CPS and set it "
            "to ON, keep it within a metre or two, and press Read again.",
        messages.stopped_answering_bluetooth(m):
            "The Baofeng UV-5R Mini stopped answering over Bluetooth while it was being read. " + check + "then press Read again.",
        messages.not_responding_bluetooth("Kitchen", m):
            "Kitchen (Baofeng UV-5R Mini) isn't answering over Bluetooth. " + check + "and try again.",
        messages.not_responding_bluetooth("Kitchen", m, "Bluetooth connection lost"):
            "Couldn't reach Kitchen (Baofeng UV-5R Mini) over Bluetooth (Bluetooth connection lost). " + check + "and try again.",
        messages.written_not_verified_bluetooth("Kitchen", "24 Nov 19:58"):
            "Written to Kitchen, but the check read failed, so the radio was not verified. " + check +
            "and press Read to check. The previous contents are in Backups (24 Nov 19:58).",
        messages.write_interrupted_bluetooth("Kitchen", "24 Nov 19:58", "Bluetooth connection lost."):
            "Writing to Kitchen was interrupted; the radio may be half-written. Reason: Bluetooth connection lost. " + check +
            "and press Write to Kitchen. The previous contents are in Backups (24 Nov 19:58).",
    }
    for got, expected in sentences.items():
        assert got == expected
        assert not any(word in got.lower() for word in ("plug", "cable")) and "Wireless CPS" in got
        assert "…" not in got and "..." not in got and "!" not in got and "CHIRP: " not in got
    # the cable sentences keep their facts: verified or not, half-written or not, the backup, the reason
    assert messages.written_not_verified_bluetooth("A", "t").startswith(messages.written_not_verified("A", "t").split(" Unplug")[0])
    assert messages.write_interrupted_bluetooth("A", "t", "x").startswith(messages.write_interrupted_because("A", "t", "x").split(" Plug")[0])
    for cable, bluetooth in ((messages.written_not_verified("A", "t"), messages.written_not_verified_bluetooth("A", "t")),
                             (messages.write_interrupted_because("A", "t", "x"), messages.write_interrupted_bluetooth("A", "t", "x"))):
        assert cable.endswith("The previous contents are in Backups (t).") and bluetooth.endswith("The previous contents are in Backups (t).")


def test_plan_messages():
    assert messages.plan_kind(True) == "Built-in" and messages.plan_kind(False) == "Added by you"
    assert messages.plan_lands(0, None, None) == "No channel of this plan fits this radio."
    assert messages.plan_lands(1, 16, 16) == "1 channel lands on channel 16."
    assert messages.plan_lands(16, 1, 16) == "16 channels land on channels 1 to 16."
    assert messages.plan_replaces(1) == "It replaces 1 channel already on this radio."
    assert messages.plan_replaces(16) == "It replaces 16 channels already on this radio."
    assert messages.plan_clears(1, 17) == "It also clears 1 channel after channel 17."
    assert messages.plan_clears(40, 17) == "It also clears 40 channels after channel 17."
    assert messages.plan_loaded("Group plan") == "Loaded Group plan: write it to the radio when ready."
    assert messages.plan_nothing_lands("Kitchen") == "No channel of this plan fits Kitchen, so nothing was changed."
    assert messages.plan_saved("Factory", 2) == "Saved Factory (version 2) to your plans."
    assert messages.plan_empty("Kitchen") == "Kitchen has no channels to make a plan from."
    assert messages.plan_imported("Factory", 1) == "Added Factory (version 1) to your plans."
    assert messages.plan_replaced("Group plan", 3) == "Group plan is now version 3."
    assert messages.plan_replace_question("Group plan", 2, 3) == "Replace Group plan version 2 with version 3?"
    assert messages.plan_deleted("Factory") == "Deleted Factory."
    assert messages.plan_deleted_builtin_back("Group plan") == "Deleted your version of Group plan. The built-in one is back."
    assert messages.plan_offer("Group plan") == "Load Group plan onto this radio?"
    assert messages.plan_already_there("Group plan") == "Group plan is already on this radio: nothing was changed."
    assert messages.plan_already_loaded("Group plan") == "Group plan is already loaded here: write it to the radio when ready."
    assert messages.plan_version_fewer(2, 17, 16) == "Version 2 had 17 channels, this one has 16."
    assert messages.plan_version_names_lost(1) == "1 channel has no name in this version."
    assert messages.plan_version_names_lost(3) == "3 channels have no name in this version."
    assert messages.plan_same_version_kept("Group plan", 3, "2026-11-28") == \
        "The app already has a version 3 of Group plan (28 Nov). To take this file instead, delete that one in Channel plans first."
    assert messages.plan_same_version_kept("Group plan", 3, "") == \
        "The app already has a version 3 of Group plan. To take this file instead, delete that one in Channel plans first."
    assert messages.plan_replace_question("Group plan", 3, 3, "2026-11-28", "2026-12-01") == \
        "Replace Group plan version 3 (28 Nov) with version 3 (1 Dec)?"
    assert messages.plan_replace_question("Group plan", 2, 3, "2026-11-28", "2026-12-01") == \
        "Replace Group plan version 2 with version 3?"
    assert messages.plan_offer_new_version("Group plan", 3) == "Group plan has a new version (3). Load it onto this radio?"
    assert messages.plan_channel_refused("M-13 Pro (UV-5RM Plus / 5RM)") == \
        "This plan has a channel a M-13 Pro (UV-5RM Plus / 5RM) can't store, so nothing was changed."
    assert messages.plan_name_required() == "Give the plan a name."
