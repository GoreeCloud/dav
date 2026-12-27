// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.ui

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Paint
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.graphics.vector.addPathNodes
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.goreecloud.ui.material3.GoreeCloudExpressiveTheme

val Yellow = Color(0xFFFFD21F)
val Ink = Color(0xFF141414)

/**
 * The colors of the approved drawings: white with yellow and black. Yellow is a ground under black, or an icon or a line on black.
 * On white it is never text, a line or an icon, because it could not be seen well enough. ColorsTest watches over that.
 */
@Immutable
data class Palette(
    val page: Color, val text: Color, val soft: Color, val line: Color, val panel: Color,
    /** Words that can be tapped, icons and lines. */
    val brand: Color, val onBrand: Color,
    /** The main button. */
    val fill: Color, val onFill: Color,
    /** The small buttons and the middle of the portrait. */
    val quiet: Color,
    /** What is chosen of two. */
    val tint: Color, val onTint: Color,
    /** The place where somebody is, in the bar. */
    val here: Color, val onHere: Color, val hereIcon: Color,
    val hero: Color, val onHero: Color, val track: Color, val ring: Color, val good: Color, val onGood: Color, val warning: Color,
    val on: Color, val knobOn: Color, val off: Color, val knobOff: Color
)

internal val Light = Palette(
    page = Color.White, text = Ink, soft = Color(0xFF5F5F5B), line = Color(0xFFE7E7E4), panel = Color(0xFFF4F4F1), brand = Ink, onBrand = Color.White,
    fill = Yellow, onFill = Ink, quiet = Color(0xFFEFEFEB), tint = Color(0xFFFFF3BD), onTint = Ink, here = Ink, onHere = Color.White, hereIcon = Yellow,
    hero = Color(0xFFF4F4F1), onHero = Color(0xFF4A4A46), track = Color(0xFFDDDDD8), ring = Ink, good = Ink, onGood = Yellow, warning = Ink,
    on = Ink, knobOn = Yellow, off = Color(0xFFE7E7E4), knobOff = Color(0xFF5F5F5B))
internal val Dark = Palette(
    page = Color(0xFF101010), text = Color(0xFFF5F5F2), soft = Color(0xFFADADA8), line = Color(0xFF2C2C2A), panel = Color(0xFF1C1C1A), brand = Color(0xFFF5F5F2), onBrand = Ink,
    fill = Yellow, onFill = Ink, quiet = Color(0xFF2C2C2A), tint = Color(0xFF3A3314), onTint = Color(0xFFF5F5F2), here = Color(0xFF343432), onHere = Color.White, hereIcon = Yellow,
    hero = Color(0xFF1C1C1A), onHero = Color(0xFFCACAC5), track = Color(0xFF3A3A38), ring = Color(0xFFF5F5F2), good = Yellow, onGood = Ink, warning = Yellow,
    on = Yellow, knobOn = Ink, off = Color(0xFF3A3A38), knobOff = Color(0xFFADADA8))

private val LocalPalette = staticCompositionLocalOf { Light }
val look: Palette @Composable get() = LocalPalette.current
private val LocalStill = staticCompositionLocalOf { false }

@Composable
fun ConnectTheme(dark: Boolean = isSystemInDarkTheme(), still: Boolean = false, content: @Composable () -> Unit) {
    val p = if (dark) Dark else Light
    GoreeCloudExpressiveTheme(customAccent = Yellow, darkTheme = dark, reduceMotion = still) {
        MaterialTheme(
            colorScheme = MaterialTheme.colorScheme.copy(
                primary = p.brand, onPrimary = p.onBrand, primaryContainer = p.tint, onPrimaryContainer = p.onTint,
                secondary = p.brand, onSecondary = p.onBrand, secondaryContainer = p.here, onSecondaryContainer = p.onHere,
                tertiary = p.brand, onTertiary = p.onBrand, tertiaryContainer = p.tint, onTertiaryContainer = p.onTint,
                background = p.page, onBackground = p.text, surface = p.page, onSurface = p.text, surfaceVariant = p.panel, onSurfaceVariant = p.soft,
                surfaceContainerLowest = p.page, surfaceContainerLow = p.page, surfaceContainer = p.panel, surfaceContainerHigh = p.panel,
                surfaceContainerHighest = p.panel, outlineVariant = p.line, surfaceTint = p.brand),
            typography = MaterialTheme.typography, shapes = MaterialTheme.shapes
        ) { CompositionLocalProvider(LocalPalette provides p, LocalStill provides still, content = content) }
    }
}

// The calendar page, the contact card and the ring of the approved icon

private fun path(data: String): Path = PathParser().parsePathString(data).toPath()
private val rightArc = path("M86.5 25.03A45 45 0 0 1 80.86 105.72")
private val rightTip = path("M70.99 109.71L84.84 115.59L76.87 95.86Z")
private val leftArc = path("M41.5 102.97A45 45 0 0 1 47.14 22.28")
private val leftTip = path("M57.01 18.29L43.16 12.41L51.13 32.14Z")
private val shoulders = path("M72 72V70C72 65 77 63.8 82 63.8C87 63.8 92 65 92 70V72Z")
private val pageTop = path("M42.65 41H61.35A7.65 7.65 0 0 1 69 48.65V54.16H35V48.65A7.65 7.65 0 0 1 42.65 41Z")

private fun DrawScope.box(color: Color, x: Float, y: Float, w: Float, h: Float, r: Float) =
    drawRoundRect(color, Offset(x, y), Size(w, h), CornerRadius(r))

/**
 * In the space of the icon, 128 by 128. [behind] is the ground, which also separates the page from the card.
 * The card is black, or white on a dark ground. The page is yellow, or white on a yellow ground.
 */
fun DrawScope.pageAndCard(behind: Color, alpha: Float = 1f) {
    val gold = behind == Yellow
    val dark = !gold && behind.luminance() < 0.2f
    val card = if (dark) Color.White else Ink
    val face = if (dark) Ink else Color.White
    val mark = if (gold) Yellow else Color.White
    // Fades as one picture, so that nothing shines through.
    val canvas = drawContext.canvas
    if (alpha < 1f) canvas.saveLayer(Rect(0f, 0f, 128f, 128f), Paint().also { it.alpha = alpha })
    rotate(11f, Offset(76f, 64f)) {
        box(card, 62f, 42f, 32f, 42f, 7f)
        drawCircle(face, 5f, Offset(82f, 56f))
        drawPath(shoulders, face)
    }
    rotate(-9f, Offset(54f, 66f)) {
        box(behind, 30.5f, 36.5f, 43f, 56f, 11.65f)
        box((if (gold) Color.White else Yellow), 35f, 41f, 34f, 47f, 7.65f)
        drawPath(pageTop, card)
        box(Ink, 40.21f, 59.32f, 9.18f, 9.18f, 2.66f)
        box(Ink, 54.61f, 59.32f, 9.18f, 9.18f, 2.66f)
        box(Ink, 40.21f, 73.66f, 9.18f, 9.18f, 2.66f)
        box(mark, 54.61f, 73.66f, 9.18f, 9.18f, 2.66f)
    }
    if (alpha < 1f) canvas.restore()
}

fun DrawScope.ringOfArrows(color: Color) {
    val line = Stroke(8f, cap = StrokeCap.Round)
    val edge = Stroke(4f, join = StrokeJoin.Round)
    for (arc in listOf(rightArc, leftArc)) drawPath(arc, color, style = line)
    for (tip in listOf(rightTip, leftTip)) {
        drawPath(tip, color)
        drawPath(tip, color, style = edge)
    }
}

/** The icon without its tile. The ring turns while the app works, unless the person wants less motion. */
@Composable
fun RingArt(size: Dp, behind: Color, modifier: Modifier = Modifier, turning: Boolean = false) {
    val color = if (behind == Yellow) Ink else look.ring
    val angle = if (turning && !LocalStill.current) {
        val turn = rememberInfiniteTransition(label = "sync")
        val now by turn.animateFloat(0f, 360f, infiniteRepeatable(tween(2_400, easing = LinearEasing), RepeatMode.Restart), label = "ring")
        now
    } else 0f
    Canvas(modifier.size(size)) {
        scale(this.size.width / 120f, Offset.Zero) {
            translate(-4f, -4f) {
                rotate(angle, Offset(64f, 64f)) { ringOfArrows(color) }
                pageAndCard(behind)
            }
        }
    }
}

/** Line icons in the style of the drawings. */
object Icons {
    private fun icon(vararg data: String, width: Float = 2f, mirror: Boolean = false): ImageVector =
        ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f, autoMirror = mirror).apply {
            for (d in data) addPath(
                addPathNodes(d), stroke = SolidColor(Color.Black), strokeLineWidth = width, strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round)
        }.build()

    private fun circle(x: Float, y: Float, r: Float) = "M${x - r} ${y}A$r $r 0 1 1 ${x + r} ${y}A$r $r 0 1 1 ${x - r} ${y}Z"

    val sync = icon("M20 11A8 8 0 0 0 5.5 7.5M4 4V8H8M4 13A8 8 0 0 0 18.5 16.5M20 20V16H16")
    val list = icon("M8 6H20M8 12H20M8 18H20M4 6H4.01M4 12H4.01M4 18H4.01")
    val gear = icon(circle(12f, 12f, 3.2f), "M12 3V6M12 18V21M3 12H6M18 12H21M5.6 5.6L7.7 7.7M16.3 16.3L18.4 18.4M5.6 18.4L7.7 16.3M16.3 7.7L18.4 5.6")
    val check = icon("M5 12.5L9.5 17L19 7.5", width = 2.8f)
    val next = icon("M9 5L16 12L9 19", mirror = true)
    val back = icon("M19 12H6M12 5L5 12L12 19", mirror = true)
    val warning = icon("M12 8V13M12 16.5H12.01", circle(12f, 12f, 9f), width = 2.2f)
    val clock = icon(circle(12f, 12f, 9f), "M12 7V12L15 14")
    val came = icon("M12 4V16M7 11L12 16L17 11M5 20H19")
    val went = icon("M12 16V4M7 9L12 4L17 9M5 20H19")
    val bin = icon("M5 7H19M10 7V4H14V7M7 7L8 20H16L17 7")
}
