package com.ledjacket.app.ui.settings

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.BatteryChargingFull
import androidx.compose.material.icons.rounded.LightMode
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.UsbOff
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.ledjacket.app.BuildConfig
import com.ledjacket.app.model.AppSettings
import com.ledjacket.app.model.AudioSourceMode
import com.ledjacket.app.model.AutopilotRuleSet
import com.ledjacket.app.model.HealthViewMode
import com.ledjacket.app.model.MusicSnapshot
import com.ledjacket.app.model.NodeTelemetrySim
import com.ledjacket.app.model.PhoneStatus
import com.ledjacket.app.model.ProjectionPreset
import com.ledjacket.app.model.SyntheticJacketLayout
import com.ledjacket.app.model.TestPattern
import com.ledjacket.app.ui.components.JacketHealthViewport
import com.ledjacket.app.ui.theme.LEDJacketTheme
import com.ledjacket.app.ui.theme.LjColors

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
  settings: AppSettings,
  music: MusicSnapshot,
  phoneStatus: PhoneStatus,
  simulatedWatts: Float,
  currentHistoryWatts: List<Float>,
  nodeTelemetry: List<NodeTelemetrySim>,
  selectedNodeIndex: Int?,
  modelStatusText: String,
  onSetHealthViewMode: (HealthViewMode) -> Unit,
  onSelectNode: (Int?) -> Unit,
  onLocateNode: (Int) -> Unit,
  onSetMasterBrightness: (Float) -> Unit,
  onSetGamma: (Float) -> Unit,
  onSetPowerBudgetWatts: (Float) -> Unit,
  onSetProjectionPreset: (ProjectionPreset) -> Unit,
  onRequestAudioSource: (AudioSourceMode) -> Unit,
  onSetNeuralModelEnabled: (Boolean) -> Unit,
  onResetAnalyzer: () -> Unit,
  onSetAutopilotRuleSet: (AutopilotRuleSet) -> Unit,
  onSetAutopilotIntensity: (Float) -> Unit,
  onSetTestPattern: (TestPattern) -> Unit,
  modifier: Modifier = Modifier,
) {
  Column(
    modifier = modifier
      .fillMaxSize()
      .background(LjColors.Bg)
      .verticalScroll(rememberScrollState())
      .padding(horizontal = 12.dp, vertical = 8.dp),
    verticalArrangement = Arrangement.spacedBy(10.dp),
  ) {
    // 1. Jacket Health Viewport
    SectionCard(title = "JACKET HEALTH VIEWPORT") {
      Row(
        modifier = Modifier.horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
      ) {
        HealthViewMode.entries.forEach { mode ->
          FilterChip(
            selected = settings.healthViewMode == mode,
            onClick = { onSetHealthViewMode(mode) },
            label = { Text(mode.label, fontSize = 11.sp) },
          )
        }
      }
      JacketHealthViewport(
        viewMode = settings.healthViewMode,
        nodeTelemetry = nodeTelemetry,
        selectedNodeIndex = selectedNodeIndex,
        onNodeTapped = { onSelectNode(it) },
        modifier = Modifier
          .fillMaxWidth()
          .height(210.dp),
      )
      if (settings.healthViewMode == HealthViewMode.DUAL) {
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
          Text("Power:", style = MaterialTheme.typography.labelSmall)
          Box(
            modifier = Modifier
              .weight(1f)
              .height(8.dp)
              .clip(RoundedCornerShape(4.dp))
              .background(
                Brush.horizontalGradient(listOf(Color(0xFF3B82F6), Color(0xFF22C55E), LjColors.Amber, LjColors.Red)),
              ),
          )
          Text("Temp → lightness", style = MaterialTheme.typography.labelSmall)
        }
      }
    }

    // 2. USB Placeholder + System Graphs
    Surface(
      color = LjColors.SurfaceElevated,
      shape = RoundedCornerShape(12.dp),
      border = BorderStroke(1.dp, LjColors.Amber.copy(alpha = 0.45f)),
      modifier = Modifier.fillMaxWidth(),
    ) {
      Row(
        modifier = Modifier.padding(12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
      ) {
        Icon(Icons.Rounded.UsbOff, null, tint = LjColors.Amber, modifier = Modifier.size(20.dp))
        Column {
          Text("USB link deferred to Pass 2", style = MaterialTheme.typography.titleMedium, color = LjColors.Amber)
          Text(
            "FT2232H sync-FIFO transport and packer will plug into this screen next. Telemetry below is simulated.",
            style = MaterialTheme.typography.bodySmall,
          )
        }
      }
    }

    SectionCard(title = "SYSTEM & PHONE TELEMETRY") {
      Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        MetricBox(
          label = "SIM POWER",
          value = "${simulatedWatts.toInt()} W",
          sub = "Cap ${settings.powerBudgetWatts.toInt()} W",
          color = if (simulatedWatts >= settings.powerBudgetWatts * 0.9f) LjColors.Amber else LjColors.Cyan,
          modifier = Modifier.weight(1f),
        )
        MetricBox(
          label = "PHONE BAT",
          value = "${phoneStatus.batteryPercent}%",
          sub = if (phoneStatus.isCharging) "Charging" else "Battery",
          color = LjColors.Green,
          icon = Icons.Rounded.BatteryChargingFull,
          modifier = Modifier.weight(1f),
        )
        MetricBox(
          label = "THERMAL",
          value = phoneStatus.thermalStatus,
          sub = if (music.neuralActive) "NN v3" else "DSP",
          color = if (phoneStatus.thermalCode >= 2) LjColors.Red else LjColors.Cyan,
          icon = Icons.Rounded.Memory,
          modifier = Modifier.weight(1f),
        )
      }

      // LED power sparkline vs budget line
      Canvas(
        modifier = Modifier
          .fillMaxWidth()
          .height(54.dp)
          .clip(RoundedCornerShape(8.dp))
          .background(LjColors.Bg),
      ) {
        val maxW = (settings.powerBudgetWatts * 1.25f).coerceAtLeast(100f)
        val capY = size.height * (1f - (settings.powerBudgetWatts / maxW).coerceIn(0.05f, 0.95f))
        drawLine(
          color = LjColors.Red.copy(alpha = 0.65f),
          start = Offset(0f, capY),
          end = Offset(size.width, capY),
          strokeWidth = 1.2.dp.toPx(),
        )
        if (currentHistoryWatts.size >= 2) {
          val path = Path()
          currentHistoryWatts.forEachIndexed { i, w ->
            val x = (i.toFloat() / (currentHistoryWatts.size - 1)) * size.width
            val y = size.height * (1f - (w / maxW).coerceIn(0f, 1f))
            if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
          }
          drawPath(path, color = LjColors.Cyan, style = Stroke(width = 2.dp.toPx()))
        }
      }
    }

    // 3. Output Settings
    SectionCard(title = "OUTPUT & MAPPING") {
      SliderRow(
        label = "Master Brightness",
        valueText = "${(settings.masterBrightness * 100).toInt()}%",
        value = settings.masterBrightness,
        range = 0.05f..1f,
        accent = LjColors.Cyan,
        onChange = onSetMasterBrightness,
      )
      SliderRow(
        label = "Global Gamma",
        valueText = "%.2f".format(settings.gamma),
        value = settings.gamma,
        range = 1.4f..3.0f,
        accent = LjColors.Amber,
        onChange = onSetGamma,
      )
      SliderRow(
        label = "Power Budget",
        valueText = "${settings.powerBudgetWatts.toInt()} W",
        value = settings.powerBudgetWatts,
        range = 20f..300f,
        accent = LjColors.Magenta,
        onChange = onSetPowerBudgetWatts,
      )
      Text("Projection Preset", style = MaterialTheme.typography.bodySmall)
      Row(
        modifier = Modifier.horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
      ) {
        ProjectionPreset.entries.forEach { preset ->
          FilterChip(
            selected = settings.projectionPreset == preset,
            onClick = { onSetProjectionPreset(preset) },
            label = { Text(preset.label, fontSize = 11.sp) },
          )
        }
      }
    }

    // 4. Audio & Analysis
    SectionCard(title = "AUDIO & LJ_MUSIC ANALYZER") {
      Row(
        modifier = Modifier.horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
      ) {
        AudioSourceMode.entries.forEach { mode ->
          FilterChip(
            selected = settings.audioSource == mode,
            onClick = { onRequestAudioSource(mode) },
            label = { Text(mode.label, fontSize = 11.sp) },
          )
        }
      }
      Row(
        modifier = Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
      ) {
        Column(modifier = Modifier.weight(1f)) {
          Text("Neural model (v3.ljnet)", style = MaterialTheme.typography.bodyMedium)
          Text(modelStatusText, style = MaterialTheme.typography.labelSmall, color = if (music.neuralActive) LjColors.Green else LjColors.TextSecondary)
        }
        Switch(checked = settings.neuralModelEnabled, onCheckedChange = onSetNeuralModelEnabled)
      }
      OutlinedButton(
        onClick = onResetAnalyzer,
        border = BorderStroke(1.dp, LjColors.Border),
      ) {
        Icon(Icons.Rounded.Refresh, null, modifier = Modifier.size(16.dp))
        Spacer(Modifier.width(6.dp))
        Text("Reset Analyzer State", fontSize = 12.sp)
      }
    }

    // 5. Autopilot
    SectionCard(title = "AUTOPILOT") {
      Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        AutopilotRuleSet.entries.forEach { rs ->
          FilterChip(
            selected = settings.autopilotRuleSet == rs,
            onClick = { onSetAutopilotRuleSet(rs) },
            label = { Text(rs.label, fontSize = 11.sp) },
          )
        }
      }
      SliderRow(
        label = "Intensity",
        valueText = "${(settings.autopilotIntensity * 100).toInt()}%",
        value = settings.autopilotIntensity,
        range = 0f..1f,
        accent = LjColors.Amber,
        onChange = onSetAutopilotIntensity,
      )
    }

    // 6. Test Patterns
    SectionCard(title = "SERVICE TEST PATTERNS") {
      Row(
        modifier = Modifier.horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
      ) {
        TestPattern.entries.forEach { pat ->
          FilterChip(
            selected = settings.testPattern == pat,
            onClick = { onSetTestPattern(pat) },
            label = { Text(pat.label, fontSize = 11.sp) },
          )
        }
      }
    }

    // 7. About
    SectionCard(title = "ABOUT") {
      InfoRow("App Version", BuildConfig.VERSION_NAME)
      InfoRow("Music Engine", "lj::music::Analyzer (C++20 NDK)")
      InfoRow("Preview Layout", "${SyntheticJacketLayout.nodeCount} nodes · ${SyntheticJacketLayout.TOTAL_CHAINS} chains")
      InfoRow("Config Hash", "demo-synthetic-pass1")
      InfoRow("Analyzer Hops", "${music.hopIndex}")
    }

    Spacer(Modifier.height(10.dp))
  }

  // Node Inspector Modal Bottom Sheet
  val selectedSim = selectedNodeIndex?.let { idx -> nodeTelemetry.find { it.nodeIndex == idx } }
  if (selectedSim != null) {
    ModalBottomSheet(
      onDismissRequest = { onSelectNode(null) },
      sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
      containerColor = LjColors.SurfaceElevated,
    ) {
      Column(
        modifier = Modifier
          .fillMaxWidth()
          .padding(horizontal = 20.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
      ) {
        Text("Node #${selectedSim.nodeIndex} · ${selectedSim.portLabel}:${selectedSim.slot}", style = MaterialTheme.typography.titleLarge)
        Text("UID: ${selectedSim.uid}  |  Panel: ${selectedSim.panelName}", style = MaterialTheme.typography.labelSmall)
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
          MetricBox("TEMP", "${"%.1f".format(selectedSim.tempC)}°C", "Simulated", LjColors.Amber, modifier = Modifier.weight(1f))
          MetricBox("VDD", "${"%.2f".format(selectedSim.voltageV)} V", "Simulated", LjColors.Green, modifier = Modifier.weight(1f))
          MetricBox("EST PWR", "${"%.1f".format(selectedSim.estWatts)} W", "Simulated", LjColors.Cyan, modifier = Modifier.weight(1f))
        }
        InfoRow("CRC Errors", "${selectedSim.crcErrors}")
        InfoRow("Sample Age", "${selectedSim.sampleAgeMs} ms")
        Button(
          onClick = {
            onLocateNode(selectedSim.nodeIndex)
            onSelectNode(null)
          },
          colors = ButtonDefaults.buttonColors(containerColor = LjColors.Cyan),
          modifier = Modifier.fillMaxWidth(),
        ) {
          Icon(Icons.Rounded.LightMode, null, tint = Color(0xFF001419), modifier = Modifier.size(16.dp))
          Spacer(Modifier.width(6.dp))
          Text("Locate on Dashboard Preview", color = Color(0xFF001419), fontWeight = FontWeight.Bold)
        }
        Spacer(Modifier.height(14.dp))
      }
    }
  }
}

@Composable
private fun SectionCard(title: String, content: @Composable () -> Unit) {
  Surface(
    color = LjColors.Surface,
    shape = RoundedCornerShape(14.dp),
    border = BorderStroke(1.dp, LjColors.Border),
    modifier = Modifier.fillMaxWidth(),
  ) {
    Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
      Text(title, style = MaterialTheme.typography.titleSmall)
      content()
    }
  }
}

@Composable
private fun SliderRow(
  label: String,
  valueText: String,
  value: Float,
  range: ClosedFloatingPointRange<Float>,
  accent: Color,
  onChange: (Float) -> Unit,
) {
  Column {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
      Text(label, style = MaterialTheme.typography.bodyMedium)
      Text(valueText, style = MaterialTheme.typography.labelSmall, color = accent, fontWeight = FontWeight.Bold)
    }
    Slider(
      value = value,
      onValueChange = onChange,
      valueRange = range,
      colors = SliderDefaults.colors(thumbColor = accent, activeTrackColor = accent),
    )
  }
}

@Composable
private fun MetricBox(
  label: String,
  value: String,
  sub: String,
  color: Color,
  icon: androidx.compose.ui.graphics.vector.ImageVector? = null,
  modifier: Modifier = Modifier,
) {
  Column(
    modifier = modifier
      .clip(RoundedCornerShape(10.dp))
      .background(LjColors.Bg)
      .border(1.dp, LjColors.Border, RoundedCornerShape(10.dp))
      .padding(8.dp),
    verticalArrangement = Arrangement.spacedBy(2.dp),
  ) {
    Row(verticalAlignment = Alignment.CenterVertically) {
      if (icon != null) {
        Icon(icon, null, tint = color, modifier = Modifier.size(11.dp))
        Spacer(Modifier.width(3.dp))
      }
      Text(label, fontSize = 8.sp, fontFamily = FontFamily.Monospace, color = LjColors.TextMuted)
    }
    Text(value, fontSize = 14.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold, color = color, maxLines = 1)
    Text(sub, fontSize = 9.sp, color = LjColors.TextSecondary, maxLines = 1)
  }
}

@Composable
private fun InfoRow(label: String, value: String) {
  Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
    Text(label, style = MaterialTheme.typography.bodySmall)
    Text(value, style = MaterialTheme.typography.labelSmall, color = LjColors.TextPrimary)
  }
}

@Preview(showBackground = true, backgroundColor = 0xFF090B10, widthDp = 412, heightDp = 915)
@Composable
private fun SettingsScreenPreview() {
  LEDJacketTheme {
    SettingsScreen(
      settings = AppSettings(),
      music = MusicSnapshot(hopIndex = 1234, neuralActive = true),
      phoneStatus = PhoneStatus(82, false, "Nominal", 0),
      simulatedWatts = 64f,
      currentHistoryWatts = List(30) { i -> 40f + (i % 8) * 12f },
      nodeTelemetry = emptyList(),
      selectedNodeIndex = null,
      modelStatusText = "v3.ljnet active",
      onSetHealthViewMode = {},
      onSelectNode = {},
      onLocateNode = {},
      onSetMasterBrightness = {},
      onSetGamma = {},
      onSetPowerBudgetWatts = {},
      onSetProjectionPreset = {},
      onRequestAudioSource = {},
      onSetNeuralModelEnabled = {},
      onResetAnalyzer = {},
      onSetAutopilotRuleSet = {},
      onSetAutopilotIntensity = {},
      onSetTestPattern = {},
    )
  }
}
