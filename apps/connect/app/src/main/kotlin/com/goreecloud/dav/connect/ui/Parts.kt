// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LocalTextStyle
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.LineBreak
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Text in one of the sizes of the drawings. */
@Composable
fun Words(
    text: String, size: Int, line: Int, modifier: Modifier = Modifier, color: Color = look.text,
    weight: FontWeight = FontWeight.Normal, align: TextAlign? = null, tight: Boolean = false
) = Text(
    text, modifier, color, textAlign = align,
    style = LocalTextStyle.current.copy(
        fontSize = size.sp, lineHeight = line.sp, fontWeight = weight, letterSpacing = if (tight) (-0.4).sp else 0.sp,
        lineBreak = if (tight) LineBreak.Heading else LineBreak.Paragraph))

@Composable
fun Heading(text: String, modifier: Modifier = Modifier, size: Int = 28, line: Int = 34) =
    Words(text, size, line, modifier.semantics { heading() }, weight = FontWeight.Bold, tight = true)

@Composable
fun Section(text: String, modifier: Modifier = Modifier) =
    Heading(text, modifier.padding(top = 28.dp, bottom = 4.dp), 21, 27)

@Composable
fun Softly(text: String, modifier: Modifier = Modifier, color: Color = look.soft) = Words(text, 16, 23, modifier, color)

@Composable
fun MainButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, enabled: Boolean = true) = Button(
    onClick, modifier.fillMaxWidth().heightIn(min = 58.dp), enabled, RoundedCornerShape(20.dp),
    ButtonDefaults.buttonColors(look.brand, look.onBrand)
) { Text(text, fontSize = 17.sp, lineHeight = 22.sp, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center) }

@Composable
fun QuietButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, color: Color = look.brand) = TextButton(
    onClick, modifier.fillMaxWidth().heightIn(min = 50.dp), shape = RoundedCornerShape(18.dp), colors = ButtonDefaults.textButtonColors(contentColor = color)
) { Text(text, fontSize = 16.sp, lineHeight = 21.sp, fontWeight = FontWeight.SemiBold, textAlign = TextAlign.Center) }

@Composable
fun SmallButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier) = Button(
    onClick, modifier.heightIn(min = 48.dp), shape = RoundedCornerShape(16.dp), contentPadding = PaddingValues(horizontal = 18.dp),
    colors = ButtonDefaults.buttonColors(look.tint, look.onTint)
) { Text(text, fontSize = 16.sp, lineHeight = 21.sp, fontWeight = FontWeight.SemiBold) }

@Composable
fun LinkButton(text: String, onClick: () -> Unit, modifier: Modifier = Modifier, describe: String = text) = TextButton(
    onClick, modifier.heightIn(min = 48.dp).semantics { contentDescription = describe }, contentPadding = PaddingValues(horizontal = 4.dp),
    colors = ButtonDefaults.textButtonColors(contentColor = look.brand)
) { Text(text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold) }

/** The switch itself. The row around it takes the taps and speaks. */
@Composable
fun Knob(on: Boolean, modifier: Modifier = Modifier) = Box(
    modifier.size(48.dp, 28.dp).background(if (on) look.brand else look.off, CircleShape)
) { Box(Modifier.offset(if (on) 23.dp else 3.dp, 3.dp).size(22.dp).background(if (on) look.onBrand else look.knobOff, CircleShape)) }

@Composable
fun Done(modifier: Modifier = Modifier, describe: String = "Allowed") = Box(
    modifier.size(34.dp).background(look.good, CircleShape), Alignment.Center
) { Icon(Icons.check, describe, Modifier.size(20.dp), look.page) }

@Composable
fun Go() = Icon(Icons.next, null, Modifier.size(20.dp), look.soft)

/** One line of a list. Lists are calm: a thin line between the rows, no boxes. */
@Composable
fun Line(
    name: String, detail: String, modifier: Modifier = Modifier, last: Boolean = false, min: Dp = 64.dp, line: Color = look.line, soft: Color = look.soft,
    onClick: (() -> Unit)? = null, start: (@Composable () -> Unit)? = null, above: String? = null, end: @Composable () -> Unit = {}
) = Row(
    modifier.fillMaxWidth().then(if (onClick != null) Modifier.clickable(role = Role.Button, onClick = onClick) else Modifier)
        .drawBehind { if (!last) drawRect(line, Offset(0f, size.height - 1.dp.toPx()), Size(size.width, 1.dp.toPx())) }
        .heightIn(min = min).padding(vertical = 9.dp),
    Arrangement.spacedBy(14.dp), Alignment.CenterVertically
) {
    start?.invoke()
    Column(Modifier.weight(1f)) {
        if (above != null) Words(above, 14, 20, color = soft)
        Words(name, 17, 22, weight = FontWeight.SemiBold)
        if (detail.isNotEmpty()) Words(detail, 14, 19, color = soft)
    }
    end()
}

@Composable
fun SwitchLine(
    name: String, detail: String, on: Boolean, onChange: (Boolean) -> Unit, modifier: Modifier = Modifier, last: Boolean = false, min: Dp = 64.dp,
    enabled: Boolean = true, start: (@Composable () -> Unit)? = null
) = Line(name, detail, modifier.toggleable(on, enabled, Role.Switch, onValueChange = onChange), last, min, start = start) { Knob(on, Modifier.padding(horizontal = 6.dp)) }

@Composable
fun ChoiceLine(name: String, detail: String, chosen: Boolean, onChoose: () -> Unit, last: Boolean = false) =
    Line(name, detail, Modifier.selectable(chosen, role = Role.RadioButton, onClick = onChoose), last, 60.dp) { RadioButton(chosen, null, Modifier.padding(end = 6.dp)) }

/** The color that a calendar has everywhere. */
@Composable
fun Mark(color: Color) = Box(Modifier.size(12.dp, 36.dp).background(color, RoundedCornerShape(6.dp)))

/** A field with only a line under it. */
@Composable
fun Field(
    label: String, value: String, onChange: (String) -> Unit, modifier: Modifier = Modifier, hint: String = "", lines: Int = 1, error: String? = null,
    keyboard: KeyboardOptions = KeyboardOptions.Default, hidden: VisualTransformation = VisualTransformation.None, onDone: () -> Unit = {}
) {
    val brand = if (error == null) look.brand else look.warning
    BasicTextField(
        value, onChange, modifier.fillMaxWidth().semantics { contentDescription = label }, singleLine = lines == 1, minLines = lines,
        textStyle = LocalTextStyle.current.copy(color = look.text, fontSize = 18.sp, lineHeight = 24.sp, fontWeight = FontWeight.Medium),
        cursorBrush = SolidColor(look.brand), keyboardOptions = keyboard, visualTransformation = hidden, 
        // With an action of our own, "Next" would no longer go to the next field.
        keyboardActions = if (keyboard.imeAction == ImeAction.Next) KeyboardActions.Default else KeyboardActions { onDone() }
    ) { inner ->
        Column(Modifier.drawBehind { drawRect(brand, Offset(0f, size.height - 2.dp.toPx()), Size(size.width, 2.dp.toPx())) }.padding(2.dp, 6.dp, 2.dp, 10.dp)) {
            Words(label, 14, 19, color = brand, weight = FontWeight.Medium)
            Spacer(Modifier.height(4.dp))
            Box {
                if (value.isEmpty() && hint.isNotEmpty()) Words(hint, 18, 24, color = look.soft)
                inner()
            }
        }
    }
    if (error != null) Words(error, 14, 20, Modifier.padding(top = 8.dp), look.warning, FontWeight.Medium)
}

@Composable
fun BackButton(onBack: () -> Unit, modifier: Modifier = Modifier, color: Color = look.text) =
    IconButton(onBack, modifier.offset((-12).dp)) { Icon(Icons.back, "Back", tint = color) }

/**
 * A page that scrolls, with what matters most always at the bottom. Stays readable on a wide screen.
 * While somebody types, the bottom scrolls too. Otherwise the keyboard and the buttons leave no room for the fields.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun Sheet(modifier: Modifier = Modifier, top: @Composable ColumnScope.() -> Unit = {}, bottom: @Composable ColumnScope.() -> Unit = {}, body: @Composable ColumnScope.() -> Unit) =
    Box(modifier.fillMaxSize(), Alignment.TopCenter) {
        val typing = WindowInsets.isImeVisible
        val foot: @Composable ColumnScope.() -> Unit = {
            Column(Modifier.widthIn(max = 600.dp).align(Alignment.CenterHorizontally).fillMaxWidth().padding(24.dp, 6.dp, 24.dp, 24.dp), content = bottom)
        }
        Column(Modifier.fillMaxSize()) {
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState())) {
                top()
                Column(Modifier.widthIn(max = 600.dp).align(Alignment.CenterHorizontally).fillMaxWidth().padding(24.dp, 18.dp, 24.dp, 12.dp), content = body)
                if (typing) foot()
            }
            if (!typing) foot()
        }
    }

/** The colored top of a page, with a soft curve below. */
@Composable
fun Hill(height: Dp, modifier: Modifier = Modifier, curve: Dp = 32.dp, draw: DrawScope.() -> Unit = {}, content: @Composable BoxScope.() -> Unit = {}) {
    val color = look.hero
    Box(modifier.fillMaxWidth().height(height)) {
        Canvas(Modifier.fillMaxSize()) {
            val edge = size.height - curve.toPx()
            drawPath(Path().apply {
                moveTo(0f, 0f); lineTo(size.width, 0f); lineTo(size.width, edge)
                quadraticTo(size.width / 2, size.height + curve.toPx(), 0f, edge); close()
            }, color)
            draw()
        }
        content()
    }
}

/** The big ring of the setup, in the middle of a hill. It closes from step to step. */
fun DrawScope.bigRing(center: Offset, track: Color, ring: Color, part: Float) {
    val r = 86.dp.toPx()
    val corner = Offset(center.x - r, center.y - r)
    drawCircle(track, r, center, style = Stroke(13.dp.toPx()))
    if (part > 0f) drawArc(ring, -90f, 360f * part, false, corner, Size(2 * r, 2 * r), style = Stroke(13.dp.toPx(), cap = StrokeCap.Round))
}

/** Draws in the space of the icon, with its middle at [center]. */
fun DrawScope.asIcon(center: Offset, size: Dp, block: DrawScope.() -> Unit) {
    val s = size.toPx() / 128f
    translate(center.x - 64f * s, center.y - 64f * s) { scale(s, Offset.Zero) { block() } }
}

@Composable
fun Gap(height: Int) = Spacer(Modifier.height(height.dp))
