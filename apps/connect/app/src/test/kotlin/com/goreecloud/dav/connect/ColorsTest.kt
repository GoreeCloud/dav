// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import com.goreecloud.dav.connect.ui.Dark
import com.goreecloud.dav.connect.ui.Light
import com.goreecloud.dav.connect.ui.Yellow
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner

/** Everybody can read the words and see the switches, in light and in dark. The numbers are those of WCAG 2.2, level AA. */
@RunWith(RobolectricTestRunner::class)
class ColorsTest {
    private fun contrast(a: Color, b: Color): Float {
        val (low, high) = listOf(a.luminance(), b.luminance()).sorted()
        return (high + 0.05f) / (low + 0.05f)
    }

    @Test
    fun wordsCanBeRead() {
        for ((name, p) in listOf("light" to Light, "dark" to Dark)) for ((what, pair) in mapOf(
            "text" to (p.text to p.page), "text on the panel" to (p.text to p.panel), "soft" to (p.soft to p.page), "soft on the panel" to (p.soft to p.panel), "soft on the choice" to (p.soft to p.tint),
            "brand" to (p.brand to p.page), "brand on the choice" to (p.brand to p.tint), "main button" to (p.onFill to p.fill), "small button" to (p.text to p.quiet), "choice" to (p.onTint to p.tint),
            "bar" to (p.onHere to p.here), "hero" to (p.onHero to p.hero), "warning" to (p.warning to p.page), "warning on the panel" to (p.warning to p.panel)
        )) assertTrue("$name, $what: ${contrast(pair.first, pair.second)}", contrast(pair.first, pair.second) >= 4.5f)
    }

    @Test
    fun shapesCanBeSeen() {
        for ((name, p) in listOf("light" to Light, "dark" to Dark)) for ((what, pair) in mapOf(
            "switch on" to (p.on to p.page), "its knob" to (p.knobOn to p.on), "knob of a switch that is off" to (p.knobOff to p.off), "check mark" to (p.onGood to p.good), "check" to (p.good to p.page),
            "ring" to (p.ring to p.hero), "part of the ring" to (p.ring to p.track), "icon in the bar" to (p.hereIcon to p.here)
        )) assertTrue("$name, $what: ${contrast(pair.first, pair.second)}", contrast(pair.first, pair.second) >= 3f)
    }

    @Test
    fun yellowIsNeverWrittenOnWhite() {
        val words = with(Light) { listOf(text, soft, brand, onTint, onHero, warning, ring, good) }
        assertTrue(words.none { it == Yellow })
        assertTrue(contrast(Yellow, Light.page) < 3f)
    }
}
