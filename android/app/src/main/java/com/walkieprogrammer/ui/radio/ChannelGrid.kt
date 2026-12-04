package com.walkieprogrammer.ui.radio

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.gestures.scrollBy
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.LocalPinnableContainer
import androidx.compose.ui.layout.PinnableContainer
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.dp
import androidx.compose.ui.zIndex
import com.walkieprogrammer.model.Row as ChannelRow
import com.walkieprogrammer.ui.Texts
import com.walkieprogrammer.ui.theme.Palette

private data class Col(val key: String, val title: String, val width: Int)

/** The Windows grid's columns. Checkbox + Ch + Name + RX + TX = 338 dp, so both frequencies show at 360 dp. Cells wrap. */
private val COLUMNS = listOf(
    Col("ch", Texts.COL_CH, 36), Col("name", Texts.COL_NAME, 96), Col("rx", Texts.COL_RX, 88), Col("tx", Texts.COL_TX, 88),
    Col("rxt", Texts.COL_RX_TONE, 72), Col("txt", Texts.COL_TX_TONE, 72), Col("pwr", Texts.COL_POWER, 68), Col("bw", Texts.COL_BW, 44),
    Col("skip", Texts.COL_SKIP, 44), Col("notes", Texts.COL_NOTES, 260),
)
private const val CHECK_WIDTH = 30
/** Auto-scroll starts when the finger is this close to the list's top or bottom edge. */
private val EDGE = 48.dp
/** The drop line's thickness. */
private val DROP_LINE = 2.dp

private fun ChannelRow.cell(key: String): String = when (key) {
    "ch" -> number.toString(); "name" -> name; "rx" -> rx; "tx" -> tx; "rxt" -> rx_tone; "txt" -> tx_tone
    "pwr" -> power; "bw" -> bw; "skip" -> skip; "notes" -> notes; else -> ""
}

/**
 * The drag in progress: the row being dragged, where the finger is (in the list's own pixels) and the pin that keeps
 * that row composed while auto-scroll carries it out of view (its gesture would otherwise be cancelled).
 */
private class DragState {
    var dragged by mutableStateOf<Int?>(null)
    var pointerY by mutableFloatStateOf(0f)
    var pin: PinnableContainer.PinnedHandle? = null

    fun end() {
        dragged = null
        pin?.release()
        pin = null
    }
}

/** The channel number of the visible row under [y], or null outside the rows ([dropTarget] on the shown rows). */
private fun LazyListState.rowAt(y: Float): Int? {
    val items = layoutInfo.visibleItemsInfo
    return dropTarget(y, items.map { it.offset.toFloat() }, items.lastOrNull()?.size?.toFloat() ?: 0f)?.let { items[it].key as? Int }
}

/**
 * The channel grid of a radio page. Rows come from the page as Python trimmed them (1000-channel radios: used rows
 * plus a short empty tail), keyed by channel number. In [selectMode] a checkbox column appears and a tap toggles the
 * row; otherwise a tap opens the editor. Either way the tap is [onTap]: the page decides what it means.
 *
 * Drag: hold a row (long press), then move. The row lifts, a line shows where it will land and the list scrolls when
 * the finger nears its top or bottom edge; letting go over a row calls [onDrop] (dragged channel, channel dropped on).
 * A long press released without moving is still a tap: the tap is only cancelled once the held finger moves. Drags
 * are ignored while [dragEnabled] is false (a job is running).
 */
@Composable
fun ChannelGrid(
    rows: List<ChannelRow>,
    selectMode: Boolean,
    selected: Set<Int>,
    onTap: (ChannelRow) -> Unit,
    modifier: Modifier = Modifier,
    dragEnabled: Boolean = false,
    onDrop: (dragged: Int, target: Int) -> Unit = { _, _ -> },
) {
    val hScroll = rememberScrollState()
    val listState = rememberLazyListState()
    val drag = remember { DragState() }
    val canDrag by rememberUpdatedState(dragEnabled)
    val drop by rememberUpdatedState(onDrop)
    val edgePx = with(LocalDensity.current) { EDGE.toPx() }
    val target by remember { derivedStateOf { if (drag.dragged == null) null else listState.rowAt(drag.pointerY) } }

    // auto-scroll while the finger is within EDGE of the top or bottom, faster the closer it gets
    LaunchedEffect(drag.dragged) {
        if (drag.dragged == null) return@LaunchedEffect
        while (true) {
            withFrameNanos { }
            val height = listState.layoutInfo.viewportSize.height.toFloat()
            val y = drag.pointerY
            val step = when {
                y < edgePx -> -(edgePx - y.coerceAtLeast(0f)) / 4f
                y > height - edgePx -> (y.coerceAtMost(height) - (height - edgePx)) / 4f
                else -> 0f
            }
            if (step != 0f) listState.scrollBy(step)
        }
    }

    Column(modifier.horizontalScroll(hScroll)) {
        Row(Modifier.background(Palette.bg).padding(vertical = 6.dp)) {
            if (selectMode) Text("", modifier = Modifier.width(CHECK_WIDTH.dp))
            COLUMNS.forEach { c ->
                Text(c.title, style = MaterialTheme.typography.labelLarge, color = Palette.accent2,
                    modifier = Modifier.width(c.width.dp).padding(horizontal = 4.dp))
            }
        }
        HorizontalDivider(color = Palette.border)
        LazyColumn(Modifier.fillMaxSize(), state = listState) {
            items(rows, key = { it.number }) { row ->
                val isSelected = selectMode && row.number in selected
                val bg = when {
                    isSelected -> Palette.accent
                    row.number % 2 == 0 -> Palette.field2
                    else -> Palette.field
                }
                val fg: Color = when {
                    isSelected -> Palette.selFg
                    row.empty -> Palette.dim
                    else -> Palette.text
                }
                val isDragged = drag.dragged == row.number
                val isTarget = target == row.number && !isDragged
                val pinnable = LocalPinnableContainer.current
                Row(
                    Modifier
                        .zIndex(if (isDragged) 1f else 0f)
                        .graphicsLayer {
                            if (isDragged) {
                                alpha = 0.75f
                                shadowElevation = 8.dp.toPx()
                                translationY = -3.dp.toPx()
                            }
                        }
                        .drawWithContent {
                            drawContent()
                            // the drop line: the dragged channel will start where this row starts
                            if (isTarget) drawRect(Palette.accent, size = Size(size.width, DROP_LINE.toPx()))
                        }
                        .background(bg)
                        .pointerInput(row.number) {
                            try {
                                detectDragGesturesAfterLongPress(
                                    onDragStart = { at ->
                                        val top = listState.layoutInfo.visibleItemsInfo.firstOrNull { it.key == row.number }?.offset
                                        if (canDrag && top != null) {
                                            drag.pin = pinnable?.pin()
                                            drag.pointerY = top + at.y
                                            drag.dragged = row.number
                                        }
                                    },
                                    onDrag = { change, amount ->
                                        if (drag.dragged == row.number) {
                                            change.consume()
                                            drag.pointerY += amount.y
                                        }
                                    },
                                    onDragEnd = {
                                        val d = drag.dragged
                                        val t = target
                                        if (d == row.number) drag.end()
                                        if (d == row.number && t != null && canDrag) drop(d, t)
                                    },
                                    onDragCancel = { if (drag.dragged == row.number) drag.end() },
                                )
                            } finally {
                                // the gesture was cancelled with the row (rows changed): never leave a lifted row behind
                                if (drag.dragged == row.number) drag.end()
                            }
                        }
                        .clickable { onTap(row) }
                        .heightIn(min = 32.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (selectMode) {
                        // a plain glyph rather than a Checkbox per row keeps 1000-row radios smooth
                        Text(if (isSelected) "☑" else "☐", style = MaterialTheme.typography.bodyLarge, color = fg,
                            modifier = Modifier.width(CHECK_WIDTH.dp).padding(horizontal = 6.dp))
                    }
                    COLUMNS.forEach { c ->
                        Text(row.cell(c.key), style = MaterialTheme.typography.bodySmall, color = fg,
                            modifier = Modifier.width(c.width.dp).padding(horizontal = 4.dp))
                    }
                }
            }
        }
    }
}
