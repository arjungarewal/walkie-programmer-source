package com.walkieprogrammer.ui.sheets

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.walkieprogrammer.model.CopyResult
import com.walkieprogrammer.model.CopyTarget
import com.walkieprogrammer.radio.RadioService
import com.walkieprogrammer.radio.UiState
import com.walkieprogrammer.ui.Labels
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.dialogs.ConfirmDialog
import com.walkieprogrammer.ui.theme.Palette
import com.walkieprogrammer.ui.widgets.Field
import com.walkieprogrammer.ui.widgets.NeonButton
import com.walkieprogrammer.ui.widgets.QuietButton
import com.walkieprogrammer.ui.widgets.Sheet
import com.walkieprogrammer.ui.widgets.SheetTitle
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Open the copy sheet: from a radio's page ([src] set, [numbers] = its selection) or from Home (both pickers). */
data class CopyRequest(val src: String?, val numbers: List<Int> = emptyList())

private const val PREVIEW_DEBOUNCE_MS = 300L

private enum class Picker { SOURCE, TARGET }

/**
 * "Copy [n] channels from <source> to [target ▾] starting at channel [k]" (spec 5.6), with a name prefix when the
 * target has names. The preview is recomputed 300 ms after every change and shows what lands where, the core's
 * conversion notes and an overwrite warning; Copy asks first when it overwrites. Afterwards the service opens the
 * target radio's page with the core's "copied in" banner. Selection: none = every used channel; else exactly those.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun CopySheet(state: UiState, request: CopyRequest, onClose: () -> Unit) {
    val scope = rememberCoroutineScope()
    val fromHome = request.src == null
    var src by remember { mutableStateOf(request.src ?: defaultSource(state.radios)) }
    var targets by remember { mutableStateOf<List<CopyTarget>?>(null) }
    var dst by remember { mutableStateOf<String?>(null) }
    var nameLength by remember { mutableStateOf(0) }
    var start by remember { mutableStateOf("1") }
    var prefix by remember { mutableStateOf("") }
    var preview by remember { mutableStateOf<CopyResult?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var open by remember { mutableStateOf<Picker?>(null) }
    var working by remember { mutableStateOf(false) }
    var confirm by remember { mutableStateOf<CopyResult?>(null) }

    val source = state.radios.firstOrNull { it.id == src }
    val target = targets?.firstOrNull { it.id == dst }
    val numbers = if (fromHome) emptyList() else request.numbers

    /** busy -> the status line and the sheet; a core sentence -> the sheet; anything else -> the error sheet. */
    fun fail(e: Exception) = sheetFailure(e, { message = it }, onClose)

    LaunchedEffect(src) {
        val s = src ?: return@LaunchedEffect
        targets = null; dst = null; preview = null; nameLength = 0
        try {
            val list = RadioService.copyTargets(s)
            targets = list
            dst = list.firstOrNull { it.has_image }?.id
            if (dst == null && list.isNotEmpty()) open = Picker.TARGET
        } catch (e: Exception) { fail(e) }
    }

    LaunchedEffect(dst) {
        val s = src ?: return@LaunchedEffect
        val d = dst ?: return@LaunchedEffect
        try {
            val page = RadioService.pageOf(d)
            nameLength = page.name_length
            start = defaultStart(RadioService.firstFree(d), page.channel_count).toString()
            prefix = if (page.name_length > 0) RadioService.defaultPrefix(s) else ""
        } catch (e: Exception) { fail(e) }
    }

    // the preview follows every change, 300 ms after the last one (a newer change cancels the wait)
    LaunchedEffect(src, dst, start, prefix) {
        val s = src ?: return@LaunchedEffect
        val d = dst ?: return@LaunchedEffect
        delay(PREVIEW_DEBOUNCE_MS)
        val k = start.trim().toIntOrNull()?.takeIf { it >= 1 }
        if (k == null) { preview = null; message = Texts.COPY_BAD_START; return@LaunchedEffect }
        try {
            preview = RadioService.copyPreview(s, d, numbers, k, prefix)
            message = null
        } catch (e: Exception) { fail(e) }
    }

    /** Copy (one call at a time): a fresh preview first; when it overwrites and is not yet [confirmed], ask. */
    fun copy(confirmed: Boolean) {
        val s = src ?: return
        val d = dst ?: return
        val k = start.trim().toIntOrNull()?.takeIf { it >= 1 } ?: run { message = Texts.COPY_BAD_START; return }
        if (working) return
        working = true
        scope.launch {
            try {
                val fresh = RadioService.copyPreview(s, d, numbers, k, prefix)
                preview = fresh
                if (!confirmed && fresh.overwrites.isNotEmpty()) {
                    confirm = fresh
                } else {
                    RadioService.copyApply(s, d, numbers, k, prefix)
                    onClose()
                }
            } catch (e: Exception) {
                fail(e)
            } finally {
                working = false
            }
        }
    }

    confirm?.let { c ->
        ConfirmDialog(Texts.COPY_CONFIRM_TITLE, Texts.copyConfirm(c.overwrites, target?.name.orEmpty()), yes = Labels.COPY, danger = true,
            yesEnabled = !state.busy && !working, onNo = { confirm = null }, onYes = { confirm = null; copy(confirmed = true) })
    }

    Sheet(onDismiss = onClose) {
        SheetTitle(Texts.COPY_TITLE)
        Spacer(Modifier.height(10.dp))
        when {
            src == null || (fromHome && state.radios.count(::hasImage) < 2) ->
                Text(Texts.COPY_NEED_TWO, style = MaterialTheme.typography.bodyMedium, color = Palette.text)
            targets?.isEmpty() == true -> Text(Texts.COPY_NO_TARGET, style = MaterialTheme.typography.bodyMedium, color = Palette.text)
            // the body takes the room the title and the buttons leave, and scrolls: the buttons always stay on screen
            else -> Column(Modifier.weight(1f, fill = false).verticalScroll(rememberScrollState())) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp),
                    itemVerticalAlignment = Alignment.CenterVertically) {
                    Word(Texts.COPY_WORD)
                    Word(Texts.channels(copyCount(numbers, source?.channels ?: 0)), strong = true)
                    Word(Texts.COPY_FROM)
                    if (fromHome) Chip(source?.name ?: Texts.COPY_CHOOSE, open == Picker.SOURCE) { open = if (open == Picker.SOURCE) null else Picker.SOURCE }
                    else Word(source?.name.orEmpty(), strong = true)
                    Word(Texts.COPY_TO_WORD)
                    Chip(target?.name ?: Texts.COPY_CHOOSE, open == Picker.TARGET) { open = if (open == Picker.TARGET) null else Picker.TARGET }
                    Word(Texts.COPY_STARTING)
                    StartField(start) { start = it.filter(Char::isDigit).take(4) }
                }
                if (open == Picker.SOURCE) {
                    Spacer(Modifier.height(8.dp))
                    state.radios.forEach { r ->
                        PickOption(r.name, listOf(modelDisplayName(r.model)), on = r.id == src, enabled = hasImage(r), banner = r.banner) {
                            if (r.id != src) src = r.id
                            open = null
                        }
                    }
                }
                if (open == Picker.TARGET) {
                    Spacer(Modifier.height(8.dp))
                    targets.orEmpty().forEach { t ->
                        PickOption(t.name, listOf(modelDisplayName(t.model)), on = t.id == dst, enabled = t.has_image, banner = t.banner) { dst = t.id; open = null }
                    }
                }
                if (nameLength > 0 && target != null) {
                    Spacer(Modifier.height(8.dp))
                    Field(prefix, { prefix = it }, Texts.FIELD_PREFIX, modifier = Modifier.fillMaxWidth())
                }
                Spacer(Modifier.height(10.dp))
                val p = preview
                if (p != null && target != null) {
                    Text(copySummary(p, target.name), style = MaterialTheme.typography.bodyMedium, color = Palette.text)
                    copyWarning(p)?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = Palette.warn, modifier = Modifier.padding(top = 4.dp)) }
                    p.notes.forEach { Text(it, style = MaterialTheme.typography.bodySmall, color = Palette.dim, modifier = Modifier.padding(top = 2.dp)) }
                }
                message?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = Palette.warn, modifier = Modifier.padding(top = 4.dp)) }
            }
        }
        Spacer(Modifier.height(14.dp))
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End), verticalArrangement = Arrangement.spacedBy(4.dp),
            modifier = Modifier.fillMaxWidth()) {
            QuietButton(Labels.CANCEL, onClick = onClose)
            val canCopy = !state.busy && !working && target?.has_image == true && (preview?.count ?: 0) > 0
            NeonButton(Labels.COPY, enabled = canCopy) { copy(confirmed = false) }
        }
    }
}

@Composable
private fun Word(text: String, strong: Boolean = false) =
    Text(text, style = MaterialTheme.typography.bodyLarge, color = if (strong) Palette.accent else Palette.text,
        fontWeight = if (strong) FontWeight.Bold else null)

/** A picker inside the sentence: the chosen name and ▾; tapping opens the list under the sentence. */
@Composable
private fun Chip(text: String, open: Boolean, onClick: () -> Unit) {
    Text("$text ${Labels.PICK}", style = MaterialTheme.typography.bodyLarge, color = Palette.accent, fontWeight = FontWeight.Bold,
        modifier = Modifier
            .background(Palette.field, RoundedCornerShape(8.dp))
            .border(1.dp, if (open) Palette.accent else Palette.border, RoundedCornerShape(8.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 10.dp, vertical = 6.dp))
}
