package com.walkieprogrammer.model

import com.google.common.truth.Truth.assertThat
import org.junit.Test

/** The Kotlin mirrors decode the grid rows, model list and reports android_api / radio_api produce. */
class ModelsTest {

    private val rowsJson = """
        [{"number": 1, "empty": false, "name": "", "rx": "430.12500", "tx": "430.12500", "rx_tone": "67.0", "tx_tone": "67.0",
          "power": "high", "bw": "FM", "skip": "S", "notes": "",
          "channel": {"number": 1, "rx_hz": 430125000, "tx_hz": 430125000, "name": "", "rx_tone": {"kind": "ctcss", "value": 67.0, "inverted": false},
                      "tx_tone": {"kind": "ctcss", "value": 67.0, "inverted": false}, "power": "high", "narrow": false, "skip": true,
                      "tx_inhibit": false, "extras": {"digital": false, "key": 0, "hop": false, "bcl": false, "reserved": "0000"}}},
         {"number": 2, "empty": true, "name": "", "rx": "", "tx": "", "rx_tone": "", "tx_tone": "", "power": "", "bw": "", "skip": "", "notes": "", "channel": null}]
    """.trimIndent()

    @Test
    fun rowsDecode() {
        val rows = WalkieJson.decodeFromString<List<Row>>(rowsJson)
        assertThat(rows).hasSize(2)
        assertThat(rows[0].channel!!.rx_tone!!.label()).isEqualTo("67.0")
        assertThat(rows[0].channel!!.extras["digital"].toString()).isEqualTo("false")
        assertThat(rows[1].empty).isTrue()
        assertThat(rows[1].channel).isNull()
    }

    @Test
    fun toneLabelsMatchPython() {
        assertThat(ToneDto("ctcss", 88.5).label()).isEqualTo("88.5")
        assertThat(ToneDto("dcs", 23.0, inverted = true).label()).isEqualTo("D023I")
        assertThat(ToneDto("dcs", 754.0).label()).isEqualTo("D754N")
    }

    @Test
    fun modelListAndReportsDecodeWithUnknownKeysIgnored() {
        val models = WalkieJson.decodeFromString<ModelList>("""{"auto": "Auto-detect", "native": ["BF-888SD"], "lab": [], "vendors": {"Baofeng": ["CHIRP: Baofeng UV-5R"]}, "extra": 1}""")
        assertThat(models.vendors["Baofeng"]).containsExactly("CHIRP: Baofeng UV-5R")
        val move = WalkieJson.decodeFromString<MoveReport>("""{"notes": ["x"], "applied": false, "extra": 1}""")
        assertThat(move.notes).containsExactly("x")
        assertThat(move.applied).isFalse()
    }
}
