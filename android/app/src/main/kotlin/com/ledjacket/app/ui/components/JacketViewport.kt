package com.ledjacket.app.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.ledjacket.app.model.AppSettings
import com.ledjacket.app.model.LayerInstance
import com.ledjacket.app.model.MusicSnapshot
import com.ledjacket.app.model.PreviewMode
import com.ledjacket.app.model.ProjectionPreset
import com.ledjacket.app.model.SampleCatalog
import com.ledjacket.app.model.SyntheticJacketLayout
import com.ledjacket.app.model.TestPattern
import com.ledjacket.app.ui.theme.LjColors
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.pow
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Interactive 2D preview of the front & back triangular-node jacket (placeholder for the
 * Pass 2 native OpenGL ES compositor). Pinch to zoom, double-tap to reset. When unzoomed
 * (zoom <= 1.05), single-finger horizontal drags pass through to HorizontalPager cleanly.
 */
@Composable
fun JacketViewport(
  music: MusicSnapshot,
  settings: AppSettings,
  activeBase: LayerInstance,
  activeOverlays: List<LayerInstance>,
  activeEffects: List<LayerInstance>,
  locatingNodeIndex: Int?,
  modifier: Modifier = Modifier,
) {
  var zoom by remember { mutableFloatStateOf(1f) }
  var pan by remember { mutableStateOf(Offset.Zero) }

  val baseItem = remember(activeBase.itemId) { SampleCatalog.find(activeBase.itemId) }
  val hasKickOverlay = activeOverlays.any { it.itemId == "ov_kick_grid" }
  val hasVocalOverlay = activeOverlays.any { it.itemId == "ov_vocal_shimmer" }
  val hasSparkleOverlay = activeOverlays.any { it.itemId == "ov_hat_sparkles" || it.itemId == "px_glyph_pulse" }
  val hasLaserOverlay = activeOverlays.any { it.itemId == "ov_laser_sweep" }
  val hasColorizeFx = activeEffects.any { it.itemId == "fx_colorize" }
  val hasStrobeFx = activeEffects.any { it.itemId == "fx_strobe_gate" }
  val triangles = remember { SyntheticJacketLayout.triangles }

  Box(
    modifier = modifier
      .clip(RoundedCornerShape(14.dp))
      .background(Color(0xFF06080C))
      .border(1.dp, LjColors.Border, RoundedCornerShape(14.dp))
      .pointerInput(Unit) {
        detectTapGestures(
          onDoubleTap = {
            zoom = 1f
            pan = Offset.Zero
          },
        )
      }
      .pointerInput(Unit) {
        awaitEachGesture {
          awaitFirstDown(requireUnconsumed = false)
          do {
            val event = awaitPointerEvent()
            val pointerCount = event.changes.count { it.pressed }
            if (pointerCount >= 2) {
              val z = event.calculateZoom()
              val p = event.calculatePan()
              zoom = (zoom * z).coerceIn(1f, 3.5f)
              if (zoom > 1.02f) {
                val maxPanX = size.width * (zoom - 1f) * 0.45f
                val maxPanY = size.height * (zoom - 1f) * 0.45f
                pan = Offset(
                  (pan.x + p.x).coerceIn(-maxPanX, maxPanX),
                  (pan.y + p.y).coerceIn(-maxPanY, maxPanY),
                )
              } else {
                pan = Offset.Zero
              }
              event.changes.forEach { it.consume() }
            } else if (zoom > 1.05f && pointerCount == 1) {
              val p = event.calculatePan()
              val maxPanX = size.width * (zoom - 1f) * 0.45f
              val maxPanY = size.height * (zoom - 1f) * 0.45f
              pan = Offset(
                (pan.x + p.x).coerceIn(-maxPanX, maxPanX),
                (pan.y + p.y).coerceIn(-maxPanY, maxPanY),
              )
              event.changes.forEach { it.consume() }
            }
          } while (event.changes.any { it.pressed })
        }
      },
  ) {
    val path = remember { Path() }

    Canvas(modifier = Modifier.fillMaxSize()) {
      // Subtle dot/grid background
      val gridStep = 28.dp.toPx()
      var gx = gridStep
      while (gx < size.width) {
        drawLine(Color(0xFF101520), Offset(gx, 0f), Offset(gx, size.height), strokeWidth = 1f)
        gx += gridStep
      }
      var gy = gridStep
      while (gy < size.height) {
        drawLine(Color(0xFF101520), Offset(0f, gy), Offset(size.width, gy), strokeWidth = 1f)
        gy += gridStep
      }

      if (settings.previewMode == PreviewMode.CANVAS) {
        // 16:9 Canvas monitor mode before projection
        val cw = size.width * 0.88f
        val ch = cw * (9f / 16f)
        val left = (size.width - cw) / 2f
        val top = (size.height - ch) / 2f
        val primary = baseItem?.primaryColor ?: LjColors.Cyan
        val secondary = baseItem?.secondaryColor ?: Color(0xFF0A1220)
        val accent = baseItem?.accentColor ?: LjColors.Magenta

        drawRect(
          brush = Brush.linearGradient(
            colors = listOf(secondary, lerp(secondary, primary, 0.35f + 0.5f * music.energy), lerp(secondary, accent, 0.4f * music.tension)),
            start = Offset(left, top),
            end = Offset(left + cw, top + ch),
          ),
          topLeft = Offset(left, top),
          size = Size(cw, ch),
        )

        // Pulsing beat ring in canvas space
        val ringR = (0.08f + 0.42f * music.beatPhase) * ch
        drawCircle(
          color = primary.copy(alpha = if (settings.blackout) 0f else (0.3f + 0.65f * music.kickEnvelope)),
          radius = ringR,
          center = Offset(left + cw * 0.5f, top + ch * 0.5f),
          style = Stroke(width = 4.dp.toPx()),
        )

        // Spectrum silhouette inside canvas
        val barW = cw / music.spectrum.size
        music.spectrum.forEachIndexed { i, v ->
          val bh = v * ch * 0.55f
          drawRect(
            color = accent.copy(alpha = if (settings.blackout) 0f else 0.72f),
            topLeft = Offset(left + i * barW, top + ch - bh),
            size = Size(barW * 0.8f, bh),
          )
        }

        drawRect(
          color = LjColors.Cyan.copy(alpha = 0.6f),
          topLeft = Offset(left, top),
          size = Size(cw, ch),
          style = Stroke(width = 1.5.dp.toPx()),
        )
        return@Canvas
      }

      // Compute viewport transform preserving aspect inside Canvas
      val padX = size.width * 0.04f
      val padY = size.height * 0.06f
      val drawW = size.width - padX * 2f
      val drawH = size.height - padY * 2f
      val center = Offset(size.width / 2f, size.height / 2f)

      val t = music.timeSeconds.toFloat()
      val basePrimary = baseItem?.primaryColor ?: LjColors.Cyan
      val baseSecondary = baseItem?.secondaryColor ?: Color(0xFF0A101C)
      val baseAccent = baseItem?.accentColor ?: LjColors.Magenta
      val limiterFactor = if (settings.previewMode == PreviewMode.AS_SENT) {
        (settings.powerBudgetWatts / 220f).coerceIn(0.32f, 1f)
      } else {
        1f
      }
      val strobeGate = if (hasStrobeFx && music.beatPhase > 0.78f && music.tension > 0.35f) 0.15f else 1f
      val masterScale = if (settings.blackout) 0f else settings.masterBrightness * limiterFactor * strobeGate
      val gammaExp = (settings.gamma / 2.2f).coerceIn(0.6f, 1.4f)

      // Faint divider between Front and Back
      drawLine(
        color = Color(0xFF1D2433),
        start = Offset(size.width * 0.5f, size.height * 0.14f),
        end = Offset(size.width * 0.5f, size.height * 0.88f),
        strokeWidth = 1.dp.toPx(),
      )

      for (tri in triangles) {
        val rawX = padX + tri.cx * drawW
        val rawY = padY + tri.cy * drawH
        val px = center.x + (rawX - center.x) * zoom + pan.x
        val py = center.y + (rawY - center.y) * zoom + pan.y
        val s = (tri.size * drawW.coerceAtMost(drawH * 1.45f)) * zoom
        val h = s * (sqrt(3f) / 2f)

        path.reset()
        if (tri.isUp) {
          path.moveTo(px, py - h * 0.55f)
          path.lineTo(px - s * 0.5f, py + h * 0.45f)
          path.lineTo(px + s * 0.5f, py + h * 0.45f)
        } else {
          path.moveTo(px - s * 0.5f, py - h * 0.45f)
          path.lineTo(px + s * 0.5f, py - h * 0.45f)
          path.lineTo(px, py + h * 0.55f)
        }
        path.close()

        val color = when {
          locatingNodeIndex != null && tri.nodeIndex == locatingNodeIndex -> {
            if ((t * 8f).toInt() % 2 == 0) Color.White else LjColors.Amber
          }
          settings.blackout -> Color(0xFF10141C)
          settings.testPattern != TestPattern.OFF -> when (settings.testPattern) {
            TestPattern.RED -> Color(0xFFFF1744)
            TestPattern.GREEN -> Color(0xFF00E676)
            TestPattern.BLUE -> Color(0xFF2979FF)
            TestPattern.WHITE_RAMP -> {
              val v = (0.15f + 0.85f * tri.u).pow(gammaExp)
              Color(v, v, v)
            }
            TestPattern.CHAINS -> chainColor(tri.chainIndex)
            TestPattern.OFF -> Color.Black
          }
          else -> {
            // Apply projection preset UVs
            val projU = when (settings.projectionPreset) {
              ProjectionPreset.FRONT_BACK_MIRRORED -> if (tri.isFront) tri.u else 1f - tri.u
              ProjectionPreset.WRAPAROUND -> if (tri.isFront) tri.u * 0.5f else 0.5f + tri.u * 0.5f
              ProjectionPreset.BACK_BILLBOARD -> if (tri.isFront) 0.5f + (tri.u - 0.5f) * 0.4f else tri.u
              ProjectionPreset.PER_PANEL -> tri.u
            }
            val projV = tri.v

            // Base procedural shader simulation driven by real lj_music outputs
            val dist = hypot(projU - 0.5f, projV - 0.5f)
            val wave = when (activeBase.itemId) {
              "sh_beat_rings" -> {
                val ringPos = (music.beatPhase * 0.9f)
                val band = (1f - kotlin.math.abs(dist - ringPos) * 5.2f).coerceIn(0f, 1f)
                (0.18f + 0.82f * band * (0.4f + 0.6f * music.kickEnvelope)).coerceIn(0f, 1f)
              }
              "sh_spectrum_horizon" -> {
                val binIdx = (projU * 63f).toInt().coerceIn(0, 63)
                val spec = music.spectrum.getOrElse(binIdx) { 0f }
                val height = (1f - projV)
                (1f - kotlin.math.abs(height - spec) * 3.5f).coerceIn(0f, 1f) * (0.35f + 0.65f * music.energy)
              }
              "sh_tension_vortex" -> {
                val angle = kotlin.math.atan2(projV - 0.5f, projU - 0.5f)
                val swirl = 0.5f + 0.5f * sin(angle * 3f + dist * 10f - t * (3f + 5f * music.tension))
                (swirl * (0.35f + 0.65f * music.tension + 0.4f * music.release)).coerceIn(0f, 1f)
              }
              "px_triangle_wave" -> {
                val diag = 0.5f + 0.5f * sin((tri.cx + tri.cy) * 14f - music.barPhase * 2f * PI.toFloat())
                diag * (0.4f + 0.6f * music.beatPulse)
              }
              "px_chain_chase" -> {
                val head = ((music.beatPhase + tri.chainIndex * 0.17f) % 1f)
                val slotPos = tri.slot / 8f
                val d = kotlin.math.abs(slotPos - head)
                (1f - d * 4.5f).coerceIn(0f, 1f)
              }
              else -> {
                val shimmer = 0.5f + 0.5f * sin(projU * 9f + t * 2.2f + cos(projV * 7f - t * 1.4f))
                (shimmer * (0.3f + 0.7f * music.energy) + music.beatPulse * 0.25f).coerceIn(0f, 1f)
              }
            }

            var c = lerp(baseSecondary, basePrimary, wave)
            if (hasColorizeFx && music.keyRoot >= 0) {
              val keyHue = (music.keyRoot / 12f) * 360f
              val tint = Color.hsv(keyHue, 0.85f, 1f)
              c = lerp(c, tint, 0.35f)
            }
            if (wave > 0.68f) {
              c = lerp(c, baseAccent, ((wave - 0.68f) * 2.4f).coerceIn(0f, 1f))
            }

            // Overlays
            if (hasKickOverlay && dist < 0.35f && music.kickEnvelope > 0.1f) {
              c = lerp(c, Color.White, music.kickEnvelope * 0.65f)
            }
            if (hasVocalOverlay) {
              val voc = music.stemLevels.getOrElse(2) { music.bands.getOrElse(3) { 0f } }
              if (projV < 0.45f) c = lerp(c, LjColors.Magenta, (voc * 0.55f).coerceIn(0f, 0.6f))
            }
            if (hasLaserOverlay) {
              val beamPos = 0.5f + 0.45f * sin(t * 2.6f)
              if (kotlin.math.abs(projU - beamPos) < 0.09f) {
                c = lerp(c, LjColors.Green, (0.4f + 0.6f * music.snareEnvelope).coerceIn(0f, 0.9f))
              }
            }
            if (hasSparkleOverlay && music.hatEnvelope > 0.25f) {
              val hash = ((tri.index * 73 + (t * 16f).toInt() * 31) and 0xFF) / 255f
              if (hash > 0.86f) c = lerp(c, Color.White, music.hatEnvelope * 0.85f)
            }
            c
          }
        }

        val finalColor = if (settings.blackout || (locatingNodeIndex != null && tri.nodeIndex == locatingNodeIndex)) {
          color
        } else {
          // Display vibrancy: avoid crushing sRGB preview colors on mobile OLED/LCD
          val gain = (masterScale * 1.32f).coerceIn(0f, 1.35f)
          val g = (gammaExp * 0.68f).coerceIn(0.65f, 1.1f)
          Color(
            red = (color.red * gain).coerceIn(0f, 1f).pow(g),
            green = (color.green * gain).coerceIn(0f, 1f).pow(g),
            blue = (color.blue * gain).coerceIn(0f, 1f).pow(g),
            alpha = 1f,
          )
        }

        drawPath(path, color = finalColor)
        drawPath(
          path,
          color = Color.Black.copy(alpha = 0.45f),
          style = Stroke(width = 0.9.dp.toPx()),
        )
      }
    }

    // Subtle FRONT / BACK labels
    if (settings.previewMode != PreviewMode.CANVAS) {
      Text(
        text = "FRONT",
        color = LjColors.TextMuted,
        fontSize = 9.sp,
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.SemiBold,
        modifier = Modifier
          .align(Alignment.TopStart)
          .padding(start = 12.dp, top = 8.dp),
      )
      Text(
        text = "BACK",
        color = LjColors.TextMuted,
        fontSize = 9.sp,
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.SemiBold,
        modifier = Modifier
          .align(Alignment.TopEnd)
          .padding(end = 12.dp, top = 8.dp),
      )
    }

    if (settings.blackout) {
      Text(
        text = "BLACKOUT",
        color = LjColors.Red,
        fontSize = 11.sp,
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.Bold,
        modifier = Modifier
          .align(Alignment.Center)
          .background(Color(0xCC090B10), RoundedCornerShape(6.dp))
          .border(1.dp, LjColors.Red.copy(alpha = 0.6f), RoundedCornerShape(6.dp))
          .padding(horizontal = 10.dp, vertical = 4.dp),
      )
    } else if (zoom > 1.05f) {
      Text(
        text = "${"%.1f".format(zoom)}x · dbl-tap reset",
        color = LjColors.Cyan,
        fontSize = 9.sp,
        fontFamily = FontFamily.Monospace,
        modifier = Modifier
          .align(Alignment.BottomEnd)
          .padding(8.dp)
          .background(Color(0xB3090B10), RoundedCornerShape(4.dp))
          .padding(horizontal = 6.dp, vertical = 2.dp),
      )
    }
  }
}

fun chainColor(chainIndex: Int): Color {
  val hue = ((chainIndex * 31) % 360).toFloat()
  return Color.hsv(hue, 0.85f, 0.95f)
}
