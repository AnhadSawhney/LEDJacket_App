package com.ledjacket.app.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.ledjacket.app.model.HealthViewMode
import com.ledjacket.app.model.NodeTelemetrySim
import com.ledjacket.app.model.SyntheticJacketLayout
import com.ledjacket.app.ui.theme.LjColors
import kotlin.math.hypot
import kotlin.math.sqrt

/**
 * Interactive front & back node-health viewport matching docs/09_app_ui.md §9.3.
 * Supports Dual (temp = lightness, power = color saturation/hue), single-variable maps,
 * and tap-to-inspect hit-testing.
 */
@Composable
fun JacketHealthViewport(
  viewMode: HealthViewMode,
  nodeTelemetry: List<NodeTelemetrySim>,
  selectedNodeIndex: Int?,
  onNodeTapped: (Int) -> Unit,
  modifier: Modifier = Modifier,
) {
  val triangles = remember { SyntheticJacketLayout.triangles }
  val telemetryByNode = remember(nodeTelemetry) { nodeTelemetry.associateBy { it.nodeIndex } }

  Box(
    modifier = modifier
      .clip(RoundedCornerShape(14.dp))
      .background(Color(0xFF06080C))
      .border(1.dp, LjColors.Border, RoundedCornerShape(14.dp))
      .pointerInput(triangles) {
        detectTapGestures { offset ->
          val padX = size.width * 0.04f
          val padY = size.height * 0.06f
          val drawW = size.width - padX * 2f
          val drawH = size.height - padY * 2f
          var bestDist = Float.MAX_VALUE
          var bestNode = -1
          for (tri in triangles) {
            val px = padX + tri.cx * drawW
            val py = padY + tri.cy * drawH
            val d = hypot(offset.x - px, offset.y - py)
            if (d < bestDist) {
              bestDist = d
              bestNode = tri.nodeIndex
            }
          }
          if (bestNode >= 0 && bestDist < 42.dp.toPx()) {
            onNodeTapped(bestNode)
          }
        }
      },
  ) {
    val path = remember { Path() }

    Canvas(modifier = Modifier.fillMaxSize()) {
      val padX = size.width * 0.04f
      val padY = size.height * 0.06f
      val drawW = size.width - padX * 2f
      val drawH = size.height - padY * 2f

      drawLine(
        color = Color(0xFF1D2433),
        start = Offset(size.width * 0.5f, size.height * 0.14f),
        end = Offset(size.width * 0.5f, size.height * 0.88f),
        strokeWidth = 1.dp.toPx(),
      )

      for (tri in triangles) {
        val px = padX + tri.cx * drawW
        val py = padY + tri.cy * drawH
        val s = tri.size * drawW.coerceAtMost(drawH * 1.45f)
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

        val sim = telemetryByNode[tri.nodeIndex]
        val fill = if (sim == null) {
          Color(0xFF1C2330)
        } else {
          val tempNorm = ((sim.tempC - 26f) / 36f).coerceIn(0f, 1f)
          val powerNorm = (sim.estWatts / 4.5f).coerceIn(0f, 1f)
          val voltNorm = ((sim.voltageV - 4.2f) / 0.8f).coerceIn(0f, 1f)
          when (viewMode) {
            HealthViewMode.DUAL -> {
              val hue = (200f - powerNorm * 190f).coerceIn(10f, 210f)
              val sat = (0.18f + 0.80f * powerNorm).coerceIn(0f, 1f)
              val value = (0.28f + 0.72f * tempNorm).coerceIn(0.2f, 1f)
              Color.hsv(hue, sat, value)
            }
            HealthViewMode.TEMP -> lerp(Color(0xFF1E3A8A), Color(0xFFFF5252), tempNorm)
            HealthViewMode.POWER -> lerp(Color(0xFF1A202C), LjColors.Amber, powerNorm)
            HealthViewMode.VOLTAGE -> lerp(LjColors.Red, LjColors.Green, voltNorm)
            HealthViewMode.CHAINS -> chainColor(tri.chainIndex)
          }
        }

        drawPath(path, color = fill)
        val isSelected = selectedNodeIndex == tri.nodeIndex
        val hasErr = (sim?.crcErrors ?: 0) > 0
        drawPath(
          path,
          color = when {
            isSelected -> Color.White
            hasErr -> LjColors.Magenta
            else -> Color.Black.copy(alpha = 0.5f)
          },
          style = Stroke(width = if (isSelected) 2.2.dp.toPx() else if (hasErr) 1.5.dp.toPx() else 0.8.dp.toPx()),
        )
      }
    }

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
      text = "BACK · Tap node to inspect",
      color = LjColors.TextMuted,
      fontSize = 9.sp,
      fontFamily = FontFamily.Monospace,
      fontWeight = FontWeight.SemiBold,
      modifier = Modifier
        .align(Alignment.TopEnd)
        .padding(end = 12.dp, top = 8.dp),
    )
    Text(
      text = "Simulated telemetry (no USB)",
      color = LjColors.Amber.copy(alpha = 0.85f),
      fontSize = 9.sp,
      fontFamily = FontFamily.Monospace,
      modifier = Modifier
        .align(Alignment.BottomStart)
        .padding(start = 10.dp, bottom = 6.dp),
    )
  }
}
