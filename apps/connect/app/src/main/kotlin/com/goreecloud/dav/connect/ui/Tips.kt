// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.ui

import androidx.activity.compose.LocalActivity
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.isTraversalGroup
import androidx.compose.ui.semantics.paneTitle
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.view.WindowCompat

enum class Spot { RING, SWITCH, ACTIVITY }

/** Where the real controls are that the tips point at. */
class Spots { val places = mutableStateMapOf<Spot, Rect>() }

fun Modifier.spot(spots: Spots, spot: Spot) = onGloballyPositioned { spots.places[spot] = it.boundsInRoot() }

private class Tip(val spot: Spot, val title: String, val text: String)

private val tips = listOf(
    Tip(Spot.RING, "Tap the ring to sync now", "It turns while it works. You rarely need it: everything also syncs by itself."),
    Tip(Spot.SWITCH, "Switch off what you do not need", "It leaves this phone, but stays on your server and with everyone else."),
    Tip(Spot.ACTIVITY, "See what came and went", "Every event and contact that was sent or received, day by day."))
val lastTip = tips.lastIndex

private val Night = Color(0xFF2A1208)
private val Gold = Color(0xFFFFD98A)

/** Covers the real screen and leaves one real control in the light. */
@Composable
fun TipOver(number: Int, spots: Spots, onNext: () -> Unit, onStop: () -> Unit) {
    val tip = tips[number]
    val focus = remember { FocusRequester() }
    LaunchedEffect(number) { focus.requestFocus() }
    // The clock and the battery stay readable on the dark cover.
    LocalActivity.current?.window?.let { window ->
        DisposableEffect(window) {
            val bars = WindowCompat.getInsetsController(window, window.decorView)
            val before = bars.isAppearanceLightStatusBars
            bars.isAppearanceLightStatusBars = false
            onDispose { bars.isAppearanceLightStatusBars = before }
        }
    }
    BoxWithConstraints(Modifier.fillMaxSize().pointerInput(Unit) { detectTapGestures { } }.semantics { paneTitle = "Tip ${number + 1} of ${tips.size}"; isTraversalGroup = true }) {
        val d = LocalDensity.current
        val found = spots.places[tip.spot]
        // A little room around the control. The ring gets a circle.
        val hole = found?.let {
            fun Rect.wider(sides: Int, above: Int, below: Int) = with(d) { Rect(left - sides.dp.toPx(), top - above.dp.toPx(), right + sides.dp.toPx(), bottom + below.dp.toPx()) }
            when (tip.spot) {
                Spot.RING -> Rect(it.center, it.width / 2 + with(d) { 8.dp.toPx() })
                Spot.SWITCH -> it.wider(12, 4, 4)
                Spot.ACTIVITY -> it.wider(8, 9, 27)     // the word is below the icon
            }
        }
        val high = with(d) { maxHeight.toPx() }
        val below = hole == null || hole.center.y < high * 0.6f
        val reach = with(d) { (if (tip.spot == Spot.RING) 72.dp else 56.dp).toPx() }
        val end = if (hole == null) 0f else if (below) hole.bottom + reach else hole.top - reach
        val across = hole?.let { if (tip.spot == Spot.SWITCH) it.right - with(d) { 42.dp.toPx() } else it.center.x } ?: 0f
        Canvas(Modifier.fillMaxSize().graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }) {
            drawRect(Night.copy(alpha = 0.985f))
            if (hole != null) {
                val round = if (tip.spot == Spot.RING) hole.width / 2 else 20.dp.toPx()
                drawRoundRect(Color.Black, hole.topLeft, hole.size, CornerRadius(round), blendMode = BlendMode.Clear)
                drawRoundRect(Gold, hole.topLeft, hole.size, CornerRadius(round), style = Stroke(3.dp.toPx()))
                drawLine(Gold, Offset(across, if (below) hole.bottom else hole.top), Offset(across, end), 3.dp.toPx())
                drawCircle(Night, 8.dp.toPx(), Offset(across, end))
                drawCircle(Gold, 8.dp.toPx(), Offset(across, end), style = Stroke(5.dp.toPx()))
            }
        }
        val top = if (hole == null) maxHeight * 0.4f else if (below) with(d) { end.toDp() } + 30.dp else (with(d) { end.toDp() } - 250.dp).coerceAtLeast(48.dp)
        Column(Modifier.offset(y = top.coerceAtMost(maxHeight - 260.dp).coerceAtLeast(24.dp)).padding(horizontal = 24.dp).widthIn(max = 480.dp)) {
            Text(tip.title, color = Color.White, fontSize = 26.sp, lineHeight = 33.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.4).sp)
            Text(tip.text, Modifier.padding(top = 8.dp), Color(0xFFFBE6D2), fontSize = 17.sp, lineHeight = 25.sp)
            Row(Modifier.padding(top = 22.dp), Arrangement.spacedBy(10.dp)) {
                Button(onNext, Modifier.focusRequester(focus).heightIn(min = 52.dp), shape = RoundedCornerShape(18.dp), colors = ButtonDefaults.buttonColors(Gold, Color(0xFF4A1A04))) {
                    Text(if (number == lastTip) "Done" else "Got it", fontSize = 17.sp, fontWeight = FontWeight.SemiBold)
                }
                if (number < lastTip) TextButton(onStop, Modifier.heightIn(min = 52.dp), colors = ButtonDefaults.textButtonColors(contentColor = Color(0xFFFFE9C4))) {
                    Text("No more tips", fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
                }
            }
        }
    }
}
