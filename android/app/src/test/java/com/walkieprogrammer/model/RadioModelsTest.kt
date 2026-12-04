package com.walkieprogrammer.model

import com.google.common.truth.Truth.assertThat
import org.junit.Test

/** The Kotlin mirrors decode what walkie_programmer/radio_api.py produces. */
class RadioModelsTest {

    @Test
    fun radioPageDecodes() {
        val page = WalkieJson.decodeFromString<RadioPage>("""{"id":"ab12cd34","name":"Abrar's BF-V12D","model":"BF-V12D","channel_count":16,"rows":[],"state":"clean","banner":"Read and backed up 24 Nov 19:58","backups":[{"path":"p","time_text":"24 Nov 19:58","kind":"read","same_as_text":"","channels":16}]}""")
        assertThat(page.backups.single().kind).isEqualTo("read")
        assertThat(page.name_length).isEqualTo(0)
        assertThat(page.power_levels).isEmpty()
    }

    @Test
    fun radioPageCarriesEditorLimits() {
        val page = WalkieJson.decodeFromString<RadioPage>("""{"id":"a","name":"A","model":"BF-888SD","channel_count":16,"name_length":0,"power_levels":["high","low"],"bands":[[400000000,480000000]]}""")
        assertThat(page.power_levels).containsExactly("high", "low").inOrder()
        assertThat(page.bands).containsExactly(listOf(400_000_000L, 480_000_000L))
    }

    @Test
    fun radioSummaryAllowsNeverRead() {
        val list = WalkieJson.decodeFromString<List<RadioSummary>>("""[{"id":"a","name":"A","model":"M","last_read":null,"last_read_text":"never","backups":0,"channels":0,"state":"no-backup","banner":""}]""")
        assertThat(list.single().last_read).isNull()
        assertThat(list.single().state).isEqualTo("no-backup")
    }

    @Test
    fun readStagedDecodesWithAndWithoutSource() {
        val json = """{"staged":"s.bin","model":"BF-V12D","description":"d","candidates":[{"id":"a","name":"A","last_read_text":"x","hint":"h","state":"clean"}],"suggested_name":"BF-V12D 1"}"""
        val r = WalkieJson.decodeFromString<ReadStaged>(json)
        assertThat(r.candidates.single().hint).isEqualTo("h")
        assertThat(r.source).isEmpty()
        assertThat(WalkieJson.decodeFromString<ReadStaged>(json.dropLast(1) + ""","source":"file:x.bin"}""").source).isEqualTo("file:x.bin")
    }

    @Test
    fun readNeedsModelDecodesWithoutAModelKey() {
        val json = """{"needs_model": true, "family": "Baofeng UV-5R family", "models": ["CHIRP: Baofeng UV-5R", "CHIRP: Baofeng UV-82"], "preferred": "CHIRP: Baofeng UV-5R", "question": "Several radios answer like this one (the Baofeng UV-5R family). Which one is it?", "description": "", "staged": ""}"""
        val r = WalkieJson.decodeFromString<ReadStaged>(json)
        assertThat(r.needs_model).isTrue()
        assertThat(r.model).isEmpty()
        assertThat(r.staged).isEmpty()
        assertThat(r.models).containsExactly("CHIRP: Baofeng UV-5R", "CHIRP: Baofeng UV-82").inOrder()
        assertThat(r.preferred).isEqualTo("CHIRP: Baofeng UV-5R")
        assertThat(r.question).startsWith("Several radios answer like this one")
        assertThat(r.family).isEqualTo("Baofeng UV-5R family")
    }

    @Test
    fun readStagedShapeIsNotANeedsModel() {
        val r = WalkieJson.decodeFromString<ReadStaged>("""{"staged":"s.bin","model":"CHIRP: Baofeng UV-5R","description":"Baofeng UV-5R, a radio of the Baofeng UV-5R family","candidates":[],"suggested_name":"UV-5R 1","source":""}""")
        assertThat(r.needs_model).isFalse()
        assertThat(r.model).isEqualTo("CHIRP: Baofeng UV-5R")
        assertThat(r.models).isEmpty()
        assertThat(r.question).isEmpty()
    }

    @Test
    fun assignWriteCopyAndImportResultsDecode() {
        assertThat(WalkieJson.decodeFromString<AssignResult>("""{"radio_id":"a","banner":"b"}""").edits_kept).isFalse()
        val w = WalkieJson.decodeFromString<WriteResult>("""{"ok":false,"mismatch":[3,4],"banner":"b","backup_time_text":"t"}""")
        assertThat(w.mismatch).containsExactly(3, 4).inOrder()
        val c = WalkieJson.decodeFromString<CopyResult>("""{"count":0,"first":null,"last":null,"overwrites":[],"notes":["n"],"banner":""}""")
        assertThat(c.first).isNull()
        assertThat(c.notes).containsExactly("n")
        val i = WalkieJson.decodeFromString<ImportResult>("""{"count":2,"first":1,"notes":[],"applied":true}""")
        assertThat(i.applied).isTrue()
    }

    @Test
    fun targetsPackagesAndSavedFilesDecode() {
        val t = WalkieJson.decodeFromString<List<CopyTarget>>("""[{"id":"a","name":"A","model":"M","has_image":false,"state":"no-backup","banner":""}]""")
        assertThat(t.single().has_image).isFalse()
        assertThat(WalkieJson.decodeFromString<PackageResult>("""{"radio_id":"a","name":"A","banner":"b"}""").name).isEqualTo("A")
        val s = WalkieJson.decodeFromString<SavedFile>("""{"path":"p","kind":"walkie","name":"n","model":"m","sha":"s","already":true}""")
        assertThat(s.already).isTrue()
        val o = WalkieJson.decodeFromString<List<OtherBackup>>("""[{"path":"p","name":"n","model":"m","time_text":"t","kind":"flat"}]""")
        assertThat(o.single().kind).isEqualTo("flat")
    }

    // -- channel plans (samples are real radio_api output from the Task 3 run, rows cut short) -----------------

    @Test
    fun planSummaryDecodes() {
        val list = WalkieJson.decodeFromString<List<PlanSummary>>("""[{"id": "group-default", "name": "Group plan", "description": "Com-1..Com-16 on every radio (PMR446 1-16); Com-2..16 send the Vertel Team Talky's tone so it hears you; slot 17 (radios with more than 16 channels) is Team Talky channel 1.", "channels": 17, "updated": "2026-11-27", "updated_text": "27 Nov", "revision": 2, "builtin": true, "featured": true, "kind_text": "Built-in"}]""")
        val p = list.single()
        assertThat(p.id).isEqualTo("group-default")
        assertThat(p.name).isEqualTo("Group plan")
        assertThat(p.description).startsWith("Com-1..Com-16")
        assertThat(p.channels).isEqualTo(17)
        assertThat(p.updated).isEqualTo("2026-11-27")
        assertThat(p.updated_text).isEqualTo("27 Nov")
        assertThat(p.revision).isEqualTo(2)
        assertThat(p.builtin).isTrue()
        assertThat(p.featured).isTrue()
        assertThat(p.kind_text).isEqualTo("Built-in")
        assertThat(WalkieJson.decodeFromString<PlanSummary>("""{"id": "x"}""").revision).isEqualTo(1)
    }

    @Test
    fun planPageDecodes() {
        val page = WalkieJson.decodeFromString<PlanPage>("""{"id": "group-default", "name": "Group plan", "description": "d", "channels": 17, "updated": "2026-11-27", "updated_text": "27 Nov", "revision": 2, "builtin": true, "featured": true, "kind_text": "Built-in", "author": "Walkie Programmer", "channel_count": 17, "rows": [{"number": 2, "empty": false, "name": "Com-2", "rx": "446.01875", "tx": "446.01875", "rx_tone": "", "tx_tone": "D047N", "power": "low", "bw": "NFM", "skip": "", "notes": "", "channel": {"number": 2, "rx_hz": 446018750, "tx_hz": 446018750, "name": "Com-2", "rx_tone": null, "tx_tone": {"kind": "dcs", "value": 47, "inverted": false}, "power": "low", "narrow": true, "skip": false, "tx_inhibit": false, "extras": {}}}]}""")
        assertThat(page.id).isEqualTo("group-default")
        assertThat(page.revision).isEqualTo(2)
        assertThat(page.featured).isTrue()
        assertThat(page.author).isEqualTo("Walkie Programmer")
        assertThat(page.channel_count).isEqualTo(17)
        assertThat(page.kind_text).isEqualTo("Built-in")
        assertThat(page.rows.single().name).isEqualTo("Com-2")
        assertThat(page.rows.single().channel!!.tx_tone!!.label()).isEqualTo("D047N")
    }

    @Test
    fun planLoadPreviewDecodesWithAnEmptyWasAndADroppedSlot() {
        val fit = WalkieJson.decodeFromString<PlanFit>("""{"plan_id": "group-default", "plan_name": "Group plan", "radio_id": "d64b5bef", "count": 2, "first": 1, "last": 2, "lands": [{"number": 1, "slot": 1, "row": {"number": 1, "empty": false, "name": "", "rx": "446.00625", "tx": "446.00625", "rx_tone": "", "tx_tone": "", "power": "low", "bw": "NFM", "skip": "", "notes": "", "channel": {"number": 1, "rx_hz": 446006250, "tx_hz": 446006250, "name": "", "rx_tone": null, "tx_tone": null, "power": "low", "narrow": true, "skip": false, "tx_inhibit": false, "extras": {}}}, "was": {"number": 1, "empty": false, "name": "", "rx": "430.12500", "tx": "430.12500", "rx_tone": "67.0", "tx_tone": "67.0", "power": "high", "bw": "FM", "skip": "S", "notes": "", "channel": {"number": 1, "rx_hz": 430125000, "tx_hz": 430125000, "name": "", "rx_tone": {"kind": "ctcss", "value": 67.0, "inverted": false}, "tx_tone": {"kind": "ctcss", "value": 67.0, "inverted": false}, "power": "high", "narrow": false, "skip": true, "tx_inhibit": false, "extras": {"digital": false, "key": 0, "hop": false, "bcl": false, "reserved": "0000"}}}, "changes": true}, {"number": 2, "slot": 2, "row": {"number": 2, "empty": false, "name": "", "rx": "446.01875", "tx": "446.01875", "rx_tone": "", "tx_tone": "D047N", "power": "low", "bw": "NFM", "skip": "", "notes": "", "channel": {"number": 2, "rx_hz": 446018750, "tx_hz": 446018750, "name": "", "rx_tone": null, "tx_tone": {"kind": "dcs", "value": 47, "inverted": false}, "power": "low", "narrow": true, "skip": false, "tx_inhibit": false, "extras": {}}}, "was": null, "changes": true}], "replaces": [1], "unchanged": 0, "dropped": [{"slot": 17, "name": "Vertel-1", "reason": "the radio only has 16 channels"}], "notes": ["names are not shown on BF-888SD"], "cleared": 0, "summary": "16 channels land on channels 1 to 16.", "replaces_text": "It replaces 16 channels already on this radio.", "cleared_text": "", "banner": "", "applied": false}""")
        assertThat(fit.plan_id).isEqualTo("group-default")
        assertThat(fit.plan_name).isEqualTo("Group plan")
        assertThat(fit.radio_id).isEqualTo("d64b5bef")
        assertThat(fit.count).isEqualTo(2)
        assertThat(fit.first).isEqualTo(1)
        assertThat(fit.last).isEqualTo(2)
        assertThat(fit.lands).hasSize(2)
        assertThat(fit.lands[0].number).isEqualTo(1)
        assertThat(fit.lands[0].was!!.rx).isEqualTo("430.12500")
        assertThat(fit.lands[0].row.rx).isEqualTo("446.00625")
        assertThat(fit.lands[1].was).isNull()
        assertThat(fit.lands[1].slot).isEqualTo(2)
        assertThat(fit.lands[1].changes).isTrue()
        assertThat(fit.replaces).containsExactly(1)
        assertThat(fit.unchanged).isEqualTo(0)
        val dropped = fit.dropped.single()
        assertThat(dropped.slot).isEqualTo(17)
        assertThat(dropped.name).isEqualTo("Vertel-1")
        assertThat(dropped.reason).isEqualTo("the radio only has 16 channels")
        assertThat(fit.notes).containsExactly("names are not shown on BF-888SD")
        assertThat(fit.cleared).isEqualTo(0)
        assertThat(fit.summary).isEqualTo("16 channels land on channels 1 to 16.")
        assertThat(fit.replaces_text).isEqualTo("It replaces 16 channels already on this radio.")
        assertThat(fit.cleared_text).isEmpty()
        assertThat(fit.banner).isEmpty()
        assertThat(fit.applied).isFalse()
    }

    @Test
    fun planLoadWithNothingLandingHasNoFirstOrLast() {
        val fit = WalkieJson.decodeFromString<PlanFit>("""{"plan_id": "p", "plan_name": "P", "radio_id": "r", "count": 0, "first": null, "last": null, "lands": [], "replaces": [], "unchanged": 0, "dropped": [], "notes": [], "cleared": 0, "summary": "s", "replaces_text": "", "cleared_text": "", "banner": "", "applied": false}""")
        assertThat(fit.first).isNull()
        assertThat(fit.last).isNull()
        assertThat(fit.lands).isEmpty()
    }

    @Test
    fun planLoadApplyAlreadyThereDecodes() {
        val fit = WalkieJson.decodeFromString<PlanFit>("""{"plan_id": "group-default", "plan_name": "Group plan", "radio_id": "5f523927", "count": 16, "first": 1, "last": 16, "lands": [], "replaces": [], "unchanged": 16, "dropped": [{"slot": 17, "name": "Vertel-1", "reason": "the radio only has 16 channels"}], "notes": ["names are not shown on BF-888SD"], "cleared": 0, "summary": "16 channels land on channels 1 to 16.", "replaces_text": "", "cleared_text": "", "banner": "Group plan is already on this radio: nothing was changed.", "applied": false}""")
        assertThat(fit.applied).isFalse()
        assertThat(fit.unchanged).isEqualTo(16)
        assertThat(fit.banner).isEqualTo("Group plan is already on this radio: nothing was changed.")
    }

    @Test
    fun planSavedAndImportResultsDecode() {
        val saved = WalkieJson.decodeFromString<PlanSaved>("""{"plan_id": "b9e43cd3", "name": "Factory", "revision": 1, "banner": "Saved Factory (version 1) to your plans."}""")
        assertThat(saved.plan_id).isEqualTo("b9e43cd3")
        assertThat(saved.name).isEqualTo("Factory")
        assertThat(saved.revision).isEqualTo(1)
        assertThat(saved.banner).isEqualTo("Saved Factory (version 1) to your plans.")
        assertThat(saved.notes).isEmpty()
        val noted = WalkieJson.decodeFromString<PlanSaved>("""{"plan_id": "group-default", "name": "Group plan", "revision": 3, "notes": ["Version 2 had 17 channels, this one has 16."], "banner": "Saved Group plan (version 3) to your plans. Version 2 had 17 channels, this one has 16."}""")
        assertThat(noted.notes).containsExactly("Version 2 had 17 channels, this one has 16.")
        assertThat(noted.banner).endsWith(noted.notes.single())

        val confirm = WalkieJson.decodeFromString<PlanImport>("""{"status": "confirm", "plan_id": "group-default", "name": "Group plan", "revision": 3, "banner": "", "question": "Replace Group plan version 2 with version 3?", "staged": "C:\\Users\\x\\pending\\0c7fcf20897554a5.walkieplan"}""")
        assertThat(confirm.status).isEqualTo("confirm")
        assertThat(confirm.plan_id).isEqualTo("group-default")
        assertThat(confirm.name).isEqualTo("Group plan")
        assertThat(confirm.revision).isEqualTo(3)
        assertThat(confirm.banner).isEmpty()
        assertThat(confirm.question).isEqualTo("Replace Group plan version 2 with version 3?")
        assertThat(confirm.staged).endsWith("0c7fcf20897554a5.walkieplan")

        val imported = WalkieJson.decodeFromString<PlanImport>("""{"status": "imported", "plan_id": "b9e43cd3", "name": "Factory", "revision": 1, "banner": "Added Factory (version 1) to your plans.", "question": "", "staged": ""}""")
        assertThat(imported.status).isEqualTo("imported")
        assertThat(imported.banner).isEqualTo("Added Factory (version 1) to your plans.")
        assertThat(imported.question).isEmpty()
        assertThat(imported.staged).isEmpty()
    }

    @Test
    fun radioPageDecodesWithAndWithoutAnOffer() {
        val base = """{"id":"ab12cd34","name":"Abrar's BF-V12D","model":"BF-V12D","channel_count":16,"rows":[],"state":"clean","banner":""}"""
        assertThat(WalkieJson.decodeFromString<RadioPage>(base).offer).isNull()
        assertThat(WalkieJson.decodeFromString<RadioPage>(base.dropLast(1) + ""","offer":null}""").offer).isNull()
        val page = WalkieJson.decodeFromString<RadioPage>(base.dropLast(1) + ""","offer":{"plan_id": "group-default", "plan_name": "Group plan", "revision": 2, "text": "Load Group plan onto this radio?"}}""")
        val offer = page.offer!!
        assertThat(offer.plan_id).isEqualTo("group-default")
        assertThat(offer.plan_name).isEqualTo("Group plan")
        assertThat(offer.revision).isEqualTo(2)
        assertThat(offer.text).isEqualTo("Load Group plan onto this radio?")
    }
}
