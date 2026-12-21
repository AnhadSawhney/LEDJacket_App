package com.ledjacket.app.ui.dashboard

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.ledjacket.app.model.AppSettings
import com.ledjacket.app.model.AudioSourceMode
import com.ledjacket.app.model.AutopilotDecision
import com.ledjacket.app.model.HistoryPoint
import com.ledjacket.app.model.LayerInstance
import com.ledjacket.app.model.MusicSnapshot
import com.ledjacket.app.model.PreviewMode
import com.ledjacket.app.ui.components.JacketViewport
import com.ledjacket.app.ui.theme.LEDJacketTheme
import com.ledjacket.app.ui.theme.LjColors
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

@Composable
fun DashboardScreen(
  music: MusicSnapshot,
  history: List<HistoryPoint>,
  settings: AppSettings,
  activeBase: LayerInstance,
  activeOverlays: List<LayerInstance>,
  activeEffects: List<LayerInstance>,
  decisions: List<AutopilotDecision>,
  audioStatusText: String,
  modelStatusText: String,
  inputLevel: Float,
  tapTempoBpm: Float?,
  locatingNodeIndex: Int?,
  onRequestAudioSource: (AudioSourceMode) -> Unit,
  onTapTempo: () -> Unit,
  onNudgeTempo: (Double) -> Unit,
  onSetPreviewMode: (PreviewMode) -> Unit,
  onToggleBlackout: () -> Unit,
  modifier: Modifier = Modifier,
) {
  Column(
    modifier = modifier
      .fillMaxSize()
      .background(LjColors.Bg)
      .padding(horizontal = 12.dp, vertical = 6.dp),
    verticalArrangement = Arrangement.spacedBy(8.dp),
  ) {
    // TOP HALF: Scrollable live music analysis widgets powered by real C++ lj_music
    Column(
      modifier = Modifier
        .weight(0.56f)
        .fillMaxWidth()
        .verticalScroll(rememberScrollState()),
      verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
      AudioSourceBar(
        selected = settings.audioSource,
        inputLevel = inputLevel,
        statusText = audioStatusText,
        neuralActive = music.neuralActive,
        modelStatusText = modelStatusText,
        onSelect = onRequestAudioSource,
      )

      // Beat Clock Card
      BeatClockCard(
        music = music,
        tapTempoBpm = tapTempoBpm,
        onTapTempo = onTapTempo,
        onNudgeTempo = onNudgeTempo,
      )

      // Spectrum Card
      SpectrumCard(music = music)

      // Stems, Drums, Key
      StemsAndDrumsCard(music = music)

      // Structure & Timeline
      StructureTimelineCard(
        music = music,
        history = history,
        latestDecision = decisions.firstOrNull(),
      )
    }

    // BOTTOM HALF: Interactive 2D Jacket Preview Viewport
    Column(
      modifier = Modifier
        .weight(0.44f)
        .fillMaxWidth(),
      verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
      Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
      ) {
        Row(
          horizontalArrangement = Arrangement.spacedBy(4.dp),
          modifier = Modifier.weight(1f).horizontalScroll(rememberScrollState()),
        ) {
          PreviewMode.entries.forEach { mode ->
            val selected = settings.previewMode == mode
            FilterChip(
              selected = selected,
              onClick = { onSetPreviewMode(mode) },
              label = { Text(mode.label, fontSize = 10.sp) },
              colors = FilterChipDefaults.filterChipColors(
                selectedContainerColor = LjColors.SurfaceBright,
                selectedLabelColor = LjColors.Cyan,
                containerColor = LjColors.Surface,
              ),
              modifier = Modifier.height(30.dp),
            )
          }
        }
        Spacer(Modifier.width(6.dp))
        Surface(
          color = if (settings.blackout) LjColors.Red else LjColors.SurfaceElevated,
          shape = RoundedCornerShape(8.dp),
          border = BorderStroke(
            1.dp,
            if (settings.blackout) LjColors.Red else LjColors.Red.copy(alpha = 0.5f),
          ),
          modifier = Modifier
            .height(30.dp)
            .clickable(onClick = onToggleBlackout),
        ) {
          Row(
            modifier = Modifier.padding(horizontal = 9.dp),
            verticalAlignment = Alignment.CenterVertically,
          ) {
            Icon(
              Icons.Rounded.PowerSettingsNew,
              contentDescription = "Blackout",
              tint = if (settings.blackout) Color.White else LjColors.Red,
              modifier = Modifier.size(14.dp),
            )
            Spacer(Modifier.width(4.dp))
            Text(
              text = if (settings.blackout) "DARK" else "BLACKOUT",
              fontSize = 9.sp,
              fontFamily = FontFamily.Monospace,
              fontWeight = FontWeight.Bold,
              color = if (settings.blackout) Color.White else LjColors.Red,
            )
          }
        }
      }

      JacketViewport(
        music = music,
        settings = settings,
        activeBase = activeBase,
        activeOverlays = activeOverlays,
        activeEffects = activeEffects,
        locatingNodeIndex = locatingNodeIndex,
        modifier = Modifier
          .fillMaxWidth()
          .weight(1f),
      )
    }
  }
}

@Composable
private fun AudioSourceBar(
  selected: AudioSourceMode,
  inputLevel: Float,
  statusText: String,
  neuralActive: Boolean,
  modelStatusText: String,
  onSelect: (AudioSourceMode) -> Unit,
) {
  Surface(
    color = LjColors.Surface,
    shape = RoundedCornerShape(12.dp),
    border = BorderStroke(1.dp, LjColors.Border),
    modifier = Modifier.fillMaxWidth(),
  ) {
    Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
      Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
      ) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
          AudioSourceMode.entries.forEach { mode ->
            val isSel = mode == selected
            Box(
              modifier = Modifier
                .clip(RoundedCornerShape(7.dp))
                .background(if (isSel) LjColors.Cyan.copy(alpha = 0.2f) else LjColors.SurfaceElevated)
                .border(
                  1.dp,
                  if (isSel) LjColors.Cyan else LjColors.Border,
                  RoundedCornerShape(7.dp),
                )
                .clickable { onSelect(mode) }
                .padding(horizontal = 9.dp, vertical = 5.dp),
            ) {
              Text(
                text = mode.label,
                fontSize = 11.sp,
                fontWeight = if (isSel) FontWeight.Bold else FontWeight.Medium,
                color = if (isSel) LjColors.Cyan else LjColors.TextSecondary,
              )
            }
          }
        }
        Box(
          modifier = Modifier
            .clip(RoundedCornerShape(6.dp))
            .background(if (neuralActive) LjColors.Green.copy(alpha = 0.16f) else LjColors.SurfaceElevated)
            .border(
              1.dp,
              if (neuralActive) LjColors.Green.copy(alpha = 0.6f) else LjColors.Border,
              RoundedCornerShape(6.dp),
            )
            .padding(horizontal = 6.dp, vertical = 3.dp),
        ) {
          Text(
            text = if (neuralActive) "NN v3" else "DSP",
            fontSize = 9.sp,
            fontFamily = FontFamily.Monospace,
            fontWeight = FontWeight.Bold,
            color = if (neuralActive) LjColors.Green else LjColors.TextSecondary,
          )
        }
      }

      Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
      ) {
        Box(
          modifier = Modifier
            .weight(1f)
            .height(5.dp)
            .clip(RoundedCornerShape(3.dp))
            .background(LjColors.Bg),
        ) {
          Box(
            modifier = Modifier
              .fillMaxHeight()
              .fillMaxWidth((inputLevel * 2.2f).coerceIn(0f, 1f))
              .background(
                Brush.horizontalGradient(listOf(LjColors.Green, LjColors.Amber, LjColors.Magenta)),
              ),
          )
        }
        Text(
          text = statusText.ifBlank { modelStatusText },
          fontSize = 9.sp,
          fontFamily = FontFamily.Monospace,
          color = LjColors.TextSecondary,
          maxLines = 1,
          overflow = TextOverflow.Ellipsis,
        )
      }
    }
  }
}

@Composable
private fun BeatClockCard(
  music: MusicSnapshot,
  tapTempoBpm: Float?,
  onTapTempo: () -> Unit,
  onNudgeTempo: (Double) -> Unit,
) {
  Surface(
    color = LjColors.Surface,
    shape = RoundedCornerShape(12.dp),
    border = BorderStroke(1.dp, LjColors.Border),
    modifier = Modifier.fillMaxWidth(),
  ) {
    Row(
      modifier = Modifier
        .fillMaxWidth()
        .padding(10.dp),
      verticalAlignment = Alignment.CenterVertically,
      horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
      // Rotating Beat & Bar Clock
      Box(modifier = Modifier.size(68.dp), contentAlignment = Alignment.Center) {
        Canvas(modifier = Modifier.fillMaxSize()) {
          val stroke = 5.dp.toPx()
          val r = (size.minDimension - stroke) / 2f
          val center = Offset(size.width / 2f, size.height / 2f)

          // Bar ring background
          drawCircle(LjColors.SurfaceBright, radius = r, style = Stroke(stroke))
          // Bar phase arc
          drawArc(
            color = LjColors.Cyan,
            startAngle = -90f,
            sweepAngle = music.barPhase * 360f,
            useCenter = false,
            style = Stroke(stroke, cap = StrokeCap.Round),
            topLeft = Offset(center.x - r, center.y - r),
            size = Size(r * 2f, r * 2f),
          )

          // Beat ticks
          for (b in 0..3) {
            val ang = (-90.0 + b * 90.0) * PI / 180.0
            val p = Offset(
              center.x + cos(ang).toFloat() * (r - 10.dp.toPx()),
              center.y + sin(ang).toFloat() * (r - 10.dp.toPx()),
            )
            drawCircle(
              color = if (b == music.beatInBar) LjColors.Amber else LjColors.TextMuted.copy(alpha = 0.5f),
              radius = if (b == music.beatInBar) 4.dp.toPx() else 2.2.dp.toPx(),
              center = p,
            )
          }

          // Center beat pulse dot
          drawCircle(
            color = LjColors.Magenta.copy(alpha = 0.15f + 0.7f * music.beatPulse),
            radius = (8f + 9f * music.beatPulse).dp.toPx(),
            center = center,
          )
        }
        Text(
          text = "${music.beatInBar + 1}",
          fontSize = 18.sp,
          fontFamily = FontFamily.Monospace,
          fontWeight = FontWeight.Bold,
          color = LjColors.TextPrimary,
        )
      }

      Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
          val displayBpm = if (music.bpm > 1f) music.bpm else (tapTempoBpm ?: 0f)
          Text(
            text = if (displayBpm > 1f) "%.1f".format(displayBpm) else "--.-",
            fontSize = 26.sp,
            fontFamily = FontFamily.Monospace,
            fontWeight = FontWeight.Bold,
            color = LjColors.TextPrimary,
          )
          Text(
            text = "BPM",
            fontSize = 11.sp,
            fontFamily = FontFamily.Monospace,
            color = LjColors.Cyan,
            modifier = Modifier.padding(bottom = 4.dp),
          )
          Box(
            modifier = Modifier
              .padding(bottom = 4.dp)
              .clip(RoundedCornerShape(4.dp))
              .background(LjColors.SurfaceBright)
              .padding(horizontal = 5.dp, vertical = 1.dp),
          ) {
            Text(
              text = music.sectionLabel,
              fontSize = 8.sp,
              fontFamily = FontFamily.Monospace,
              fontWeight = FontWeight.Bold,
              color = if (music.sectionIndex == 3) LjColors.Magenta else LjColors.Amber,
            )
          }
        }
        Text(
          text = "Conf ${(music.beatConfidence * 100).toInt()}% · Bar ${music.barCount}",
          style = MaterialTheme.typography.labelSmall,
          maxLines = 1,
        )
        // Confidence bar
        Box(
          modifier = Modifier
            .fillMaxWidth()
            .height(4.dp)
            .clip(RoundedCornerShape(2.dp))
            .background(LjColors.Bg),
        ) {
          Box(
            modifier = Modifier
              .fillMaxHeight()
              .fillMaxWidth(music.beatConfidence.coerceIn(0f, 1f))
              .background(if (music.beatConfidence > 0.5f) LjColors.Green else LjColors.Amber),
          )
        }
      }

      Column(verticalArrangement = Arrangement.spacedBy(4.dp), horizontalAlignment = Alignment.End) {
        Button(
          onClick = onTapTempo,
          shape = RoundedCornerShape(8.dp),
          colors = ButtonDefaults.buttonColors(containerColor = LjColors.SurfaceBright),
          modifier = Modifier.height(30.dp),
          contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 12.dp, vertical = 0.dp),
        ) {
          Text("TAP", fontSize = 10.sp, fontFamily = FontFamily.Monospace, color = LjColors.Cyan)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
          OutlinedButton(
            onClick = { onNudgeTempo(0.5) },
            shape = RoundedCornerShape(7.dp),
            border = BorderStroke(1.dp, LjColors.Border),
            modifier = Modifier.height(26.dp),
            contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 8.dp, vertical = 0.dp),
          ) {
            Text("÷2", fontSize = 10.sp, fontFamily = FontFamily.Monospace, color = LjColors.TextPrimary)
          }
          OutlinedButton(
            onClick = { onNudgeTempo(2.0) },
            shape = RoundedCornerShape(7.dp),
            border = BorderStroke(1.dp, LjColors.Border),
            modifier = Modifier.height(26.dp),
            contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 8.dp, vertical = 0.dp),
          ) {
            Text("×2", fontSize = 10.sp, fontFamily = FontFamily.Monospace, color = LjColors.TextPrimary)
          }
        }
      }
    }
  }
}

@Composable
private fun SpectrumCard(music: MusicSnapshot) {
  val bandNames = listOf("SUB", "BAS", "LMD", "MID", "HMD", "PRS", "AIR")
  Surface(
    color = LjColors.Surface,
    shape = RoundedCornerShape(12.dp),
    border = BorderStroke(1.dp, LjColors.Border),
    modifier = Modifier.fillMaxWidth(),
  ) {
    Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
      Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text("SPECTRUM (64-BIN LOG)", style = MaterialTheme.typography.titleSmall)
        Text(
          text = "${music.centroidHz.toInt()} Hz · ${"%.1f".format(music.loudnessLufs)} LUFS",
          style = MaterialTheme.typography.labelSmall,
        )
      }
      Canvas(
        modifier = Modifier
          .fillMaxWidth()
          .height(58.dp)
          .clip(RoundedCornerShape(6.dp))
          .background(LjColors.Bg),
      ) {
        val bins = music.spectrum
        val n = bins.size.coerceAtLeast(1)
        val step = size.width / n
        for (i in 0 until n) {
          val v = bins[i].coerceIn(0f, 1f)
          val bh = (v * size.height * 0.92f).coerceAtLeast(2f)
          val frac = i.toFloat() / n
          val color = when {
            frac < 0.2f -> LjColors.Magenta
            frac < 0.55f -> LjColors.Cyan
            else -> LjColors.Amber
          }
          drawRect(
            color = color.copy(alpha = 0.85f),
            topLeft = Offset(i * step + 1f, size.height - bh),
            size = Size((step - 2f).coerceAtLeast(1f), bh),
          )
        }
      }
      Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        bandNames.forEachIndexed { idx, name ->
          val v = music.bands.getOrElse(idx) { 0f }.coerceIn(0f, 1f)
          Column(horizontalAlignment = Alignment.CenterHorizontally, modifier = Modifier.weight(1f)) {
            Box(
              modifier = Modifier
                .width(24.dp)
                .height(4.dp)
                .clip(RoundedCornerShape(2.dp))
                .background(LjColors.Bg),
            ) {
              Box(
                modifier = Modifier
                  .fillMaxHeight()
                  .fillMaxWidth(v)
                  .background(LjColors.Cyan),
              )
            }
            Text(name, fontSize = 8.sp, fontFamily = FontFamily.Monospace, color = LjColors.TextMuted)
          }
        }
      }
    }
  }
}

@Composable
private fun StemsAndDrumsCard(music: MusicSnapshot) {
  val stems = listOf(
    Triple("DRUMS", music.stemLevels.getOrElse(0) { 0f }, LjColors.Magenta),
    Triple("BASS", music.stemLevels.getOrElse(1) { 0f }, LjColors.Violet),
    Triple("VOCAL", music.stemLevels.getOrElse(2) { 0f }, LjColors.Cyan),
    Triple("OTHER", music.stemLevels.getOrElse(3) { 0f }, LjColors.Amber),
  )

  Surface(
    color = LjColors.Surface,
    shape = RoundedCornerShape(12.dp),
    border = BorderStroke(1.dp, LjColors.Border),
    modifier = Modifier.fillMaxWidth(),
  ) {
    Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
      Row(
        Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
      ) {
        Text("STEMS & TRANSIENTS", style = MaterialTheme.typography.titleSmall)
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
          DrumPill("KICK", music.kickEnvelope, LjColors.Magenta)
          DrumPill("SNARE", music.snareEnvelope, LjColors.Cyan)
          DrumPill("HAT", music.hatEnvelope, LjColors.Amber)
          Box(
            modifier = Modifier
              .clip(RoundedCornerShape(5.dp))
              .background(LjColors.SurfaceBright)
              .padding(horizontal = 6.dp, vertical = 2.dp),
          ) {
            Text(
              text = "KEY ${music.keyLabel}",
              fontSize = 9.sp,
              fontFamily = FontFamily.Monospace,
              color = LjColors.Green,
            )
          }
        }
      }

      Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        stems.forEach { (label, level, color) ->
          val shown = if (music.neuralActive) level.coerceIn(0f, 1f) else when (label) {
            "DRUMS" -> music.onsetEnvelope.coerceIn(0f, 1f)
            "BASS" -> music.bands.getOrElse(1) { 0f }.coerceIn(0f, 1f)
            "VOCAL" -> music.bands.getOrElse(3) { 0f }.coerceIn(0f, 1f)
            else -> music.energy.coerceIn(0f, 1f)
          }
          Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
              Text(label, fontSize = 9.sp, fontFamily = FontFamily.Monospace, color = LjColors.TextSecondary)
              Text("${(shown * 100).toInt()}", fontSize = 9.sp, fontFamily = FontFamily.Monospace, color = color)
            }
            Box(
              modifier = Modifier
                .fillMaxWidth()
                .height(8.dp)
                .clip(RoundedCornerShape(4.dp))
                .background(LjColors.Bg),
            ) {
              Box(
                modifier = Modifier
                  .fillMaxHeight()
                  .fillMaxWidth(shown)
                  .background(color),
              )
            }
          }
        }
      }
    }
  }
}

@Composable
private fun DrumPill(label: String, env: Float, color: Color) {
  val e = env.coerceIn(0f, 1f)
  Box(
    modifier = Modifier
      .clip(RoundedCornerShape(5.dp))
      .background(color.copy(alpha = 0.10f + 0.72f * e))
      .border(1.dp, color.copy(alpha = 0.4f + 0.5f * e), RoundedCornerShape(5.dp))
      .padding(horizontal = 5.dp, vertical = 2.dp),
  ) {
    Text(
      text = label,
      fontSize = 8.sp,
      fontFamily = FontFamily.Monospace,
      fontWeight = FontWeight.Bold,
      color = if (e > 0.55f) Color.Black else LjColors.TextPrimary,
    )
  }
}

@Composable
private fun StructureTimelineCard(
  music: MusicSnapshot,
  history: List<HistoryPoint>,
  latestDecision: AutopilotDecision?,
) {
  Surface(
    color = LjColors.Surface,
    shape = RoundedCornerShape(12.dp),
    border = BorderStroke(1.dp, LjColors.Border),
    modifier = Modifier.fillMaxWidth(),
  ) {
    Column(modifier = Modifier.padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
      Row(
        Modifier.fillMaxWidth(),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
      ) {
        Text("STRUCTURE & PREDICTION", style = MaterialTheme.typography.titleSmall)
        val dropText = if (music.timeToDrop < 16f) "DROP IN ${"%.1f".format(music.timeToDrop)}s" else music.sectionLabel
        Text(
          text = dropText,
          fontSize = 9.sp,
          fontFamily = FontFamily.Monospace,
          fontWeight = FontWeight.Bold,
          color = if (music.timeToDrop < 8f) LjColors.Magenta else LjColors.Amber,
        )
      }

      Canvas(
        modifier = Modifier
          .fillMaxWidth()
          .height(54.dp)
          .clip(RoundedCornerShape(6.dp))
          .background(LjColors.Bg),
      ) {
        val splitX = size.width * 0.78f
        // Shaded predicted future region
        drawRect(
          color = LjColors.Violet.copy(alpha = 0.14f),
          topLeft = Offset(splitX, 0f),
          size = Size(size.width - splitX, size.height),
        )
        drawLine(
          color = LjColors.TextMuted.copy(alpha = 0.5f),
          start = Offset(splitX, 0f),
          end = Offset(splitX, size.height),
          strokeWidth = 1.dp.toPx(),
        )

        if (history.size >= 2) {
          fun drawCurve(color: Color, selector: (HistoryPoint) -> Float) {
            val path = Path()
            val n = history.size
            history.forEachIndexed { i, pt ->
              val x = (i.toFloat() / (n - 1)) * splitX
              val y = size.height * (1f - selector(pt).coerceIn(0f, 1f) * 0.88f - 0.06f)
              if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
            }
            drawPath(path, color = color, style = Stroke(width = 1.8.dp.toPx()))
          }
          drawCurve(LjColors.Cyan) { it.energy }
          drawCurve(LjColors.Amber) { it.tension }
          drawCurve(LjColors.Magenta) { it.release }
        }

        // Predicted future mix dots from neural future head
        val futureW = size.width - splitX
        music.futureMix.forEachIndexed { idx, v ->
          val norm = ((v + 1.5f) / 3f).coerceIn(0.08f, 0.92f)
          val x = splitX + ((idx + 1f) / (music.futureMix.size + 1f)) * futureW
          val y = size.height * (1f - norm)
          drawCircle(LjColors.Violet, radius = 2.8.dp.toPx(), center = Offset(x, y))
        }
      }

      Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
      ) {
        LegendDot(LjColors.Cyan, "Energy")
        LegendDot(LjColors.Amber, "Tension")
        LegendDot(LjColors.Magenta, "Release")
        LegendDot(LjColors.Violet, "Predicted")
      }

      if (latestDecision != null) {
        Row(
          modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(6.dp))
            .background(LjColors.SurfaceElevated)
            .padding(horizontal = 8.dp, vertical = 5.dp),
          verticalAlignment = Alignment.CenterVertically,
        ) {
          Icon(Icons.Rounded.AutoAwesome, null, tint = LjColors.Amber, modifier = Modifier.size(13.dp))
          Spacer(Modifier.width(6.dp))
          Text(
            text = "${latestDecision.timestampText}  ${latestDecision.message}",
            fontSize = 10.sp,
            fontFamily = FontFamily.Monospace,
            color = LjColors.TextSecondary,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
          )
        }
      }
    }
  }
}

@Composable
private fun LegendDot(color: Color, label: String) {
  Row(verticalAlignment = Alignment.CenterVertically) {
    Box(Modifier.size(6.dp).clip(CircleShape).background(color))
    Spacer(Modifier.width(4.dp))
    Text(label, fontSize = 9.sp, fontFamily = FontFamily.Monospace, color = LjColors.TextMuted)
  }
}

@Preview(showBackground = true, backgroundColor = 0xFF090B10, widthDp = 412, heightDp = 915)
@Composable
private fun DashboardScreenPreview() {
  LEDJacketTheme {
    DashboardScreen(
      music = MusicSnapshot(
        bpm = 128f,
        beatConfidence = 0.87f,
        beatPhase = 0.35f,
        barPhase = 0.6f,
        beatInBar = 2,
        barCount = 12,
        kickEnvelope = 0.8f,
        snareEnvelope = 0.3f,
        hatEnvelope = 0.5f,
        energy = 0.72f,
        tension = 0.48f,
        release = 0.25f,
        keyRoot = 9,
        keyMinor = true,
        neuralActive = true,
        signalPresent = true,
        spectrum = List(64) { i -> (0.85f - i / 85f).coerceAtLeast(0.08f) },
        bands = listOf(0.8f, 0.75f, 0.5f, 0.6f, 0.4f, 0.3f, 0.25f),
        stemLevels = listOf(0.7f, 0.6f, 0.45f, 0.55f),
      ),
      history = List(40) { i -> HistoryPoint(0.4f + (i % 10) * 0.05f, i / 45f, if (i == 30) 0.9f else 0.1f, 0.5f) },
      settings = AppSettings(),
      activeBase = LayerInstance("sh_beat_rings"),
      activeOverlays = emptyList(),
      activeEffects = emptyList(),
      decisions = listOf(AutopilotDecision("22:30:12", "Bar 12 (DROP) → Base: Beat Rings")),
      audioStatusText = "Demo synth (128 BPM → lj_music)",
      modelStatusText = "v3.ljnet active",
      inputLevel = 0.45f,
      tapTempoBpm = null,
      locatingNodeIndex = null,
      onRequestAudioSource = {},
      onTapTempo = {},
      onNudgeTempo = {},
      onSetPreviewMode = {},
      onToggleBlackout = {},
    )
  }
}
