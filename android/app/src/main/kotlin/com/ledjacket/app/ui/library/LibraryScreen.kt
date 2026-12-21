package com.ledjacket.app.ui.library

import androidx.compose.animation.animateColorAsState
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.ArrowBack
import androidx.compose.material.icons.rounded.ArrowForward
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Bolt
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.GridOn
import androidx.compose.material.icons.rounded.Layers
import androidx.compose.material.icons.rounded.Movie
import androidx.compose.material.icons.rounded.PushPin
import androidx.compose.material.icons.rounded.Shuffle
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.ledjacket.app.engine.CompositorBridge
import com.ledjacket.app.engine.CompositorStats
import com.ledjacket.app.model.AppSettings
import com.ledjacket.app.model.AutopilotLevel
import com.ledjacket.app.model.BlendModeOption
import com.ledjacket.app.model.ContentKind
import com.ledjacket.app.model.IsfParamType
import com.ledjacket.app.model.KeyMode
import com.ledjacket.app.model.LayerInstance
import com.ledjacket.app.model.LayerRole
import com.ledjacket.app.model.LibraryItem
import com.ledjacket.app.model.LibrarySection
import com.ledjacket.app.model.MusicSnapshot
import com.ledjacket.app.model.PowerCost
import com.ledjacket.app.ui.components.CompositorPreviewView
import com.ledjacket.app.ui.theme.LjColors

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun LibraryScreen(
  items: List<LibraryItem>,
  activeBase: LayerInstance,
  activeOverlays: List<LayerInstance>,
  activeEffects: List<LayerInstance>,
  settings: AppSettings,
  music: MusicSnapshot,
  compositor: CompositorBridge,
  compositorStats: CompositorStats,
  contentStatus: String,
  onSelectItem: (LibraryItem) -> Unit,
  onUpdateLayer: (LayerInstance) -> Unit,
  onMoveLayer: (String, Int) -> Unit,
  onRemoveLayer: (String) -> Unit,
  onSetAutopilotLevel: (AutopilotLevel) -> Unit,
  onToggleShuffleSection: (LibrarySection) -> Unit,
  onToggleBlackout: () -> Unit,
  onImportClick: () -> Unit,
  modifier: Modifier = Modifier,
) {
  var selectedSection by remember { mutableStateOf(LibrarySection.BASE) }
  var editingLayerId by remember { mutableStateOf<String?>(null) }

  val itemsById = remember(items) { items.associateBy { it.id } }
  val stack = remember(activeBase, activeOverlays, activeEffects) {
    buildList {
      add(activeBase)
      addAll(activeOverlays)
      addAll(activeEffects)
    }
  }
  val activeIds = remember(stack) { stack.map { it.itemId }.toSet() }
  val sectionItems = remember(items, selectedSection) {
    items.filter { it.section == selectedSection }
  }
  val isShuffleOn = selectedSection in settings.shuffleSections

  Column(
    modifier = modifier
      .fillMaxSize()
      .background(LjColors.Bg),
  ) {
    // 1. Now Playing Stack
    Surface(
      color = LjColors.Surface,
      modifier = Modifier
        .fillMaxWidth()
        .padding(horizontal = 12.dp, vertical = 6.dp),
      shape = RoundedCornerShape(12.dp),
      border = BorderStroke(1.dp, LjColors.Border),
    ) {
      Column(modifier = Modifier.padding(8.dp)) {
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.SpaceBetween,
        ) {
          Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Rounded.Layers, null, tint = LjColors.Cyan, modifier = Modifier.size(15.dp))
            Spacer(Modifier.width(5.dp))
            Text("NOW PLAYING STACK", style = MaterialTheme.typography.titleSmall)
          }
          Text(
            text = "${stack.size} active · tap to mix",
            style = MaterialTheme.typography.labelSmall,
          )
        }
        Spacer(Modifier.height(6.dp))
        LazyRow(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
          items(stack, key = { it.itemId }) { layer ->
            val item = itemsById[layer.itemId] ?: return@items
            NowPlayingChip(
              item = item,
              layer = layer,
              beatPulse = music.beatPulse,
              onClick = { editingLayerId = layer.itemId },
              onLongClick = { onRemoveLayer(layer.itemId) },
            )
          }
        }
      }
    }

    // 2. Autopilot bar
    Row(
      modifier = Modifier
        .fillMaxWidth()
        .padding(horizontal = 12.dp, vertical = 2.dp),
      verticalAlignment = Alignment.CenterVertically,
      horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
      Icon(
        Icons.Rounded.AutoAwesome,
        null,
        tint = if (settings.autopilotLevel == AutopilotLevel.OFF) LjColors.TextMuted else LjColors.Amber,
        modifier = Modifier.size(15.dp),
      )
      Text("AUTO", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold)
      Row(
        modifier = Modifier
          .weight(1f)
          .clip(RoundedCornerShape(9.dp))
          .background(LjColors.Surface)
          .border(1.dp, LjColors.Border, RoundedCornerShape(9.dp))
          .padding(2.dp),
        horizontalArrangement = Arrangement.spacedBy(2.dp),
      ) {
        AutopilotLevel.entries.forEach { level ->
          val selected = level == settings.autopilotLevel
          val bg by animateColorAsState(
            if (selected) LjColors.Cyan.copy(alpha = 0.2f) else Color.Transparent,
            label = "apBg",
          )
          Box(
            modifier = Modifier
              .weight(1f)
              .clip(RoundedCornerShape(7.dp))
              .background(bg)
              .clickable { onSetAutopilotLevel(level) }
              .padding(vertical = 4.dp),
            contentAlignment = Alignment.Center,
          ) {
            Text(
              text = level.label,
              fontSize = 10.sp,
              fontWeight = if (selected) FontWeight.Bold else FontWeight.Medium,
              color = if (selected) LjColors.Cyan else LjColors.TextSecondary,
              maxLines = 1,
            )
          }
        }
      }
    }

    // 3. Section Tabs
    Row(
      modifier = Modifier
        .fillMaxWidth()
        .horizontalScroll(rememberScrollState())
        .padding(horizontal = 12.dp, vertical = 2.dp),
      horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
      LibrarySection.entries.forEach { section ->
        val selected = section == selectedSection
        FilterChip(
          selected = selected,
          onClick = { selectedSection = section },
          label = { Text(section.label, fontSize = 11.sp) },
          modifier = Modifier.height(30.dp),
          colors = FilterChipDefaults.filterChipColors(
            selectedContainerColor = LjColors.SurfaceBright,
            selectedLabelColor = LjColors.Cyan,
            containerColor = LjColors.Surface,
            labelColor = LjColors.TextSecondary,
          ),
          border = FilterChipDefaults.filterChipBorder(
            enabled = true,
            selected = selected,
            borderColor = LjColors.Border,
            selectedBorderColor = LjColors.Cyan.copy(alpha = 0.6f),
          ),
        )
      }
    }

    // Shuffle + Import row
    Row(
      modifier = Modifier
        .fillMaxWidth()
        .padding(horizontal = 14.dp),
      verticalAlignment = Alignment.CenterVertically,
      horizontalArrangement = Arrangement.SpaceBetween,
    ) {
      Row(verticalAlignment = Alignment.CenterVertically) {
        Icon(
          Icons.Rounded.Shuffle,
          null,
          tint = if (isShuffleOn) LjColors.Green else LjColors.TextMuted,
          modifier = Modifier.size(14.dp),
        )
        Spacer(Modifier.width(5.dp))
        Text("Shuffle pool", fontSize = 11.sp, color = if (isShuffleOn) LjColors.TextPrimary else LjColors.TextSecondary)
        Spacer(Modifier.width(6.dp))
        Switch(
          checked = isShuffleOn,
          onCheckedChange = { onToggleShuffleSection(selectedSection) },
          colors = SwitchDefaults.colors(checkedThumbColor = LjColors.Bg, checkedTrackColor = LjColors.Green),
        )
      }
      TextButton(onClick = onImportClick) {
        Icon(Icons.Rounded.Add, null, modifier = Modifier.size(15.dp))
        Spacer(Modifier.width(3.dp))
        Text("Import .fs / .mov", fontSize = 11.sp)
      }
    }

    // 4. Content Grid (scrollable middle region)
    LazyVerticalGrid(
      columns = GridCells.Fixed(2),
      contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
      horizontalArrangement = Arrangement.spacedBy(8.dp),
      verticalArrangement = Arrangement.spacedBy(8.dp),
      modifier = Modifier.weight(1f),
    ) {
      items(sectionItems, key = { it.id }) { item ->
        val isActive = item.id in activeIds
        LibraryItemCard(
          item = item,
          isActive = isActive,
          beatPulse = if (isActive) music.beatPulse else 0f,
          onClick = { onSelectItem(item) },
        )
      }
    }

    // 5. LIVE 16:9 GLES3 Compositor Output pinned at the bottom of the Library tab!
    CompositorPreviewView(
      compositor = compositor,
      stats = compositorStats,
      blackout = settings.blackout,
      contentStatus = contentStatus,
      onToggleBlackout = onToggleBlackout,
      modifier = Modifier
        .fillMaxWidth()
        .padding(horizontal = 12.dp, vertical = 8.dp),
    )
  }

  // Layer Inspector Bottom Sheet (Blend modes, Keying, Reorder, Dynamic ISF params)
  val currentLayer = editingLayerId?.let { id -> stack.find { it.itemId == id } }
  val currentItem = currentLayer?.let { itemsById[it.itemId] }
  if (currentLayer != null && currentItem != null) {
    ModalBottomSheet(
      onDismissRequest = { editingLayerId = null },
      sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
      containerColor = LjColors.SurfaceElevated,
    ) {
      Column(
        modifier = Modifier
          .fillMaxWidth()
          .verticalScroll(rememberScrollState())
          .padding(horizontal = 20.dp, vertical = 6.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
      ) {
        // Header + reorder + remove
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.SpaceBetween,
        ) {
          Column(modifier = Modifier.weight(1f)) {
            Text(currentItem.title, style = MaterialTheme.typography.titleLarge)
            Text(
              "${currentItem.role.name} · ${currentItem.sourceFormat} · ${currentItem.reactsTo}",
              style = MaterialTheme.typography.bodySmall,
            )
          }
          if (currentItem.role != LayerRole.BASE) {
            Row(verticalAlignment = Alignment.CenterVertically) {
              IconButton(onClick = { onMoveLayer(currentItem.id, -1) }) {
                Icon(Icons.Rounded.ArrowBack, "Move earlier", tint = LjColors.Cyan, modifier = Modifier.size(18.dp))
              }
              IconButton(onClick = { onMoveLayer(currentItem.id, 1) }) {
                Icon(Icons.Rounded.ArrowForward, "Move later", tint = LjColors.Cyan, modifier = Modifier.size(18.dp))
              }
              OutlinedButton(
                onClick = {
                  onRemoveLayer(currentItem.id)
                  editingLayerId = null
                },
                border = BorderStroke(1.dp, LjColors.Red.copy(alpha = 0.6f)),
                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 0.dp),
                modifier = Modifier.height(32.dp),
              ) {
                Icon(Icons.Rounded.DeleteOutline, null, tint = LjColors.Red, modifier = Modifier.size(15.dp))
              }
            }
          }
        }

        // Opacity / Wet-Dry Mix
        LabeledSlider(
          label = if (currentItem.role == LayerRole.EFFECT) "Wet / Dry Mix" else "Opacity",
          valueText = "${(currentLayer.opacity * 100).toInt()}%",
          value = currentLayer.opacity,
          range = 0f..1f,
          color = LjColors.Cyan,
          onChange = { onUpdateLayer(currentLayer.copy(opacity = it)) },
        )

        // Speed (supports reverse playback for HAP clips!)
        LabeledSlider(
          label = "Playback Speed",
          valueText = "${"%.2f".format(currentLayer.speed)}x",
          value = currentLayer.speed,
          range = -2.0f..2.5f,
          color = LjColors.Amber,
          onChange = { onUpdateLayer(currentLayer.copy(speed = it)) },
        )

        // Blend Mode (Overlays)
        if (currentItem.role == LayerRole.OVERLAY) {
          Text("Blend Mode", style = MaterialTheme.typography.titleSmall)
          Row(
            modifier = Modifier.horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
          ) {
            BlendModeOption.entries.forEach { mode ->
              FilterChip(
                selected = currentLayer.blendMode == mode,
                onClick = { onUpdateLayer(currentLayer.copy(blendMode = mode)) },
                label = { Text(mode.label, fontSize = 11.sp) },
              )
            }
          }

          // Keying controls
          Text("Keying", style = MaterialTheme.typography.titleSmall)
          Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            KeyMode.entries.forEach { km ->
              FilterChip(
                selected = currentLayer.keySettings.mode == km,
                onClick = {
                  onUpdateLayer(currentLayer.copy(keySettings = currentLayer.keySettings.copy(mode = km)))
                },
                label = { Text(km.label, fontSize = 11.sp) },
              )
            }
          }
          if (currentLayer.keySettings.mode != KeyMode.NONE) {
            val ks = currentLayer.keySettings
            LabeledSlider(
              label = "Threshold",
              valueText = "%.2f".format(ks.threshold),
              value = ks.threshold,
              range = 0f..1f,
              color = LjColors.Green,
              onChange = { onUpdateLayer(currentLayer.copy(keySettings = ks.copy(threshold = it))) },
            )
            LabeledSlider(
              label = "Softness",
              valueText = "%.2f".format(ks.softness),
              value = ks.softness,
              range = 0.01f..0.6f,
              color = LjColors.Green,
              onChange = { onUpdateLayer(currentLayer.copy(keySettings = ks.copy(softness = it))) },
            )
            if (ks.mode == KeyMode.CHROMA) {
              val swatches = listOf(
                0xFF00FF00.toInt() to "Green",
                0xFF0000FF.toInt() to "Blue",
                0xFF00E5FF.toInt() to "Cyan",
                0xFFFF00FF.toInt() to "Magenta",
                0xFF000000.toInt() to "Black",
              )
              Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                Text("Key Color", style = MaterialTheme.typography.bodySmall)
                swatches.forEach { (argb, _) ->
                  Box(
                    modifier = Modifier
                      .size(26.dp)
                      .clip(CircleShape)
                      .background(Color(argb))
                      .border(
                        width = if (ks.keyColorArgb == argb) 2.5.dp else 1.dp,
                        color = if (ks.keyColorArgb == argb) Color.White else LjColors.Border,
                        shape = CircleShape,
                      )
                      .clickable {
                        onUpdateLayer(currentLayer.copy(keySettings = ks.copy(keyColorArgb = argb)))
                      },
                  )
                }
              }
            }
            Row(
              modifier = Modifier.fillMaxWidth(),
              verticalAlignment = Alignment.CenterVertically,
              horizontalArrangement = Arrangement.SpaceBetween,
            ) {
              Text("Invert Key", style = MaterialTheme.typography.bodyMedium)
              Switch(
                checked = ks.invert,
                onCheckedChange = { onUpdateLayer(currentLayer.copy(keySettings = ks.copy(invert = it))) },
              )
            }
          }
        }

        // Dynamic ISF 2.0 Shader Parameters
        if (currentItem.params.isNotEmpty()) {
          Text("ISF PARAMETERS", style = MaterialTheme.typography.titleSmall)
          currentItem.params.forEach { p ->
            when (p.type) {
              IsfParamType.FLOAT -> {
                val cur = currentLayer.paramValues[p.name] ?: p.defaultFloat
                LabeledSlider(
                  label = p.label,
                  valueText = "%.2f".format(cur),
                  value = cur.coerceIn(p.min, p.max),
                  range = p.min..p.max,
                  color = LjColors.Magenta,
                  onChange = { nv ->
                    onUpdateLayer(currentLayer.copy(paramValues = currentLayer.paramValues + (p.name to nv)))
                  },
                )
              }
              IsfParamType.BOOL -> {
                val cur = (currentLayer.paramValues[p.name] ?: if (p.defaultBool) 1f else 0f) > 0.5f
                Row(
                  modifier = Modifier.fillMaxWidth(),
                  verticalAlignment = Alignment.CenterVertically,
                  horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                  Text(p.label, style = MaterialTheme.typography.bodyMedium)
                  Switch(
                    checked = cur,
                    onCheckedChange = { nv ->
                      onUpdateLayer(currentLayer.copy(paramValues = currentLayer.paramValues + (p.name to if (nv) 1f else 0f)))
                    },
                  )
                }
              }
              IsfParamType.COLOR -> {
                val curArgb = currentLayer.colorValues[p.name] ?: p.defaultColorArgb
                val palette = listOf(
                  p.defaultColorArgb,
                  0xFF00E5FF.toInt(),
                  0xFFFF2D78.toInt(),
                  0xFFFFB300.toInt(),
                  0xFF00E676.toInt(),
                  0xFF8B5CF6.toInt(),
                  0xFFFFFFFF.toInt(),
                ).distinct()
                Row(
                  modifier = Modifier.fillMaxWidth(),
                  verticalAlignment = Alignment.CenterVertically,
                  horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                  Text(p.label, style = MaterialTheme.typography.bodyMedium)
                  Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    palette.forEach { argb ->
                      Box(
                        modifier = Modifier
                          .size(22.dp)
                          .clip(CircleShape)
                          .background(Color(argb))
                          .border(
                            width = if (curArgb == argb) 2.2.dp else 1.dp,
                            color = if (curArgb == argb) Color.White else LjColors.Border,
                            shape = CircleShape,
                          )
                          .clickable {
                            onUpdateLayer(currentLayer.copy(colorValues = currentLayer.colorValues + (p.name to argb)))
                          },
                      )
                    }
                  }
                }
              }
              IsfParamType.LONG -> Unit
            }
          }
        }

        // Pin toggle
        Row(
          modifier = Modifier.fillMaxWidth(),
          verticalAlignment = Alignment.CenterVertically,
          horizontalArrangement = Arrangement.SpaceBetween,
        ) {
          Column {
            Text("Pin layer", style = MaterialTheme.typography.bodyMedium)
            Text("Autopilot will not replace pinned layers", style = MaterialTheme.typography.bodySmall)
          }
          Switch(
            checked = currentLayer.pinned,
            onCheckedChange = { onUpdateLayer(currentLayer.copy(pinned = it)) },
          )
        }
        Spacer(Modifier.height(16.dp))
      }
    }
  }
}

@Composable
private fun LabeledSlider(
  label: String,
  valueText: String,
  value: Float,
  range: ClosedFloatingPointRange<Float>,
  color: Color,
  onChange: (Float) -> Unit,
) {
  Column {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
      Text(label, style = MaterialTheme.typography.bodyMedium)
      Text(valueText, style = MaterialTheme.typography.labelSmall, color = color)
    }
    Slider(
      value = value,
      onValueChange = onChange,
      valueRange = range,
      colors = SliderDefaults.colors(thumbColor = color, activeTrackColor = color),
    )
  }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun NowPlayingChip(
  item: LibraryItem,
  layer: LayerInstance,
  beatPulse: Float,
  onClick: () -> Unit,
  onLongClick: () -> Unit,
) {
  val roleColor = when (item.role) {
    LayerRole.BASE -> LjColors.Cyan
    LayerRole.OVERLAY -> LjColors.Magenta
    LayerRole.EFFECT -> LjColors.Amber
  }
  val keyTag = if (layer.keySettings.mode != KeyMode.NONE) " · ${layer.keySettings.mode.label.take(4)}" else ""
  Row(
    modifier = Modifier
      .clip(RoundedCornerShape(9.dp))
      .background(LjColors.SurfaceElevated)
      .border(
        width = 1.dp,
        color = roleColor.copy(alpha = 0.45f + 0.45f * beatPulse),
        shape = RoundedCornerShape(9.dp),
      )
      .combinedClickable(onClick = onClick, onLongClick = onLongClick)
      .padding(horizontal = 9.dp, vertical = 6.dp),
    verticalAlignment = Alignment.CenterVertically,
  ) {
    Box(
      modifier = Modifier
        .size(9.dp)
        .clip(CircleShape)
        .background(item.primaryColor),
    )
    Spacer(Modifier.width(6.dp))
    Column {
      Row(verticalAlignment = Alignment.CenterVertically) {
        Text(
          text = item.title,
          fontSize = 11.sp,
          fontWeight = FontWeight.SemiBold,
          color = LjColors.TextPrimary,
          maxLines = 1,
          overflow = TextOverflow.Ellipsis,
        )
        if (layer.pinned) {
          Spacer(Modifier.width(3.dp))
          Icon(Icons.Rounded.PushPin, null, tint = LjColors.Amber, modifier = Modifier.size(10.dp))
        }
      }
      Text(
        text = "${item.role.name} · ${(layer.opacity * 100).toInt()}%$keyTag",
        fontSize = 8.sp,
        fontFamily = FontFamily.Monospace,
        color = roleColor,
      )
    }
  }
}

@Composable
private fun LibraryItemCard(
  item: LibraryItem,
  isActive: Boolean,
  beatPulse: Float,
  onClick: () -> Unit,
) {
  val borderColor = when {
    item.compileError != null -> LjColors.Red
    isActive -> LjColors.Cyan.copy(alpha = 0.65f + 0.35f * beatPulse)
    else -> LjColors.Border
  }
  val powerColor = when (item.powerCost) {
    PowerCost.LOW -> LjColors.Green
    PowerCost.MEDIUM -> LjColors.Amber
    PowerCost.HIGH -> LjColors.Red
  }

  Surface(
    color = LjColors.Surface,
    shape = RoundedCornerShape(12.dp),
    border = BorderStroke(if (isActive) 1.5.dp else 1.dp, borderColor),
    modifier = Modifier
      .fillMaxWidth()
      .clickable(onClick = onClick),
  ) {
    Column {
      Box(
        modifier = Modifier
          .fillMaxWidth()
          .height(60.dp)
          .background(
            Brush.linearGradient(
              colors = listOf(item.secondaryColor, item.primaryColor.copy(alpha = 0.55f), item.accentColor.copy(alpha = 0.35f)),
            ),
          ),
      ) {
        Canvas(modifier = Modifier.fillMaxSize()) {
          when (item.kind) {
            ContentKind.SHADER -> {
              drawCircle(
                color = item.primaryColor.copy(alpha = 0.5f),
                radius = size.minDimension * 0.34f,
                center = Offset(size.width * 0.5f, size.height * 0.5f),
                style = androidx.compose.ui.graphics.drawscope.Stroke(width = 2.5.dp.toPx()),
              )
              drawCircle(
                color = item.accentColor.copy(alpha = 0.7f),
                radius = size.minDimension * 0.14f,
                center = Offset(size.width * 0.5f, size.height * 0.5f),
              )
            }
            ContentKind.PIXEL -> {
              val cols = 6
              val rows = 3
              val stepX = size.width / (cols + 1)
              val stepY = size.height / (rows + 1)
              for (r in 1..rows) {
                for (c in 1..cols) {
                  drawCircle(
                    color = if ((r + c) % 2 == 0) item.primaryColor else item.accentColor.copy(alpha = 0.45f),
                    radius = 3.5.dp.toPx(),
                    center = Offset(c * stepX, r * stepY),
                  )
                }
              }
            }
            ContentKind.VIDEO -> {
              drawLine(item.accentColor.copy(alpha = 0.6f), Offset(0f, size.height * 0.75f), Offset(size.width, size.height * 0.2f), 2.5.dp.toPx())
              drawLine(item.primaryColor.copy(alpha = 0.5f), Offset(0f, size.height * 0.3f), Offset(size.width, size.height * 0.8f), 2.dp.toPx())
            }
            ContentKind.EFFECT -> {
              drawRect(
                color = item.primaryColor.copy(alpha = 0.28f),
                topLeft = Offset(size.width * 0.25f, size.height * 0.2f),
                size = androidx.compose.ui.geometry.Size(size.width * 0.5f, size.height * 0.6f),
              )
            }
          }
        }

        Row(
          modifier = Modifier
            .align(Alignment.TopStart)
            .padding(5.dp)
            .background(Color(0xB8090B10), RoundedCornerShape(5.dp))
            .padding(horizontal = 5.dp, vertical = 2.dp),
          verticalAlignment = Alignment.CenterVertically,
        ) {
          Icon(
            imageVector = when (item.kind) {
              ContentKind.VIDEO -> Icons.Rounded.Movie
              ContentKind.SHADER -> Icons.Rounded.GraphicEq
              ContentKind.PIXEL -> Icons.Rounded.GridOn
              ContentKind.EFFECT -> Icons.Rounded.AutoAwesome
            },
            contentDescription = null,
            tint = item.primaryColor,
            modifier = Modifier.size(10.dp),
          )
          Spacer(Modifier.width(3.dp))
          Text(
            text = item.sourceFormat,
            fontSize = 8.sp,
            fontFamily = FontFamily.Monospace,
            color = LjColors.TextPrimary,
          )
        }

        if (isActive) {
          Box(
            modifier = Modifier
              .align(Alignment.TopEnd)
              .padding(5.dp)
              .background(LjColors.Cyan, RoundedCornerShape(5.dp))
              .padding(horizontal = 5.dp, vertical = 2.dp),
          ) {
            Text("LIVE", fontSize = 8.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold, color = Color(0xFF001419))
          }
        }
      }

      Column(modifier = Modifier.padding(horizontal = 8.dp, vertical = 6.dp)) {
        Text(
          text = item.title,
          fontSize = 13.sp,
          fontWeight = FontWeight.SemiBold,
          color = LjColors.TextPrimary,
          maxLines = 1,
          overflow = TextOverflow.Ellipsis,
        )
        Text(
          text = item.compileError ?: item.subtitle,
          fontSize = 10.sp,
          color = if (item.compileError != null) LjColors.Red else LjColors.TextSecondary,
          maxLines = 1,
          overflow = TextOverflow.Ellipsis,
        )
        Spacer(Modifier.height(3.dp))
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
          Text(item.reactsTo, fontSize = 8.sp, fontFamily = FontFamily.Monospace, color = LjColors.Cyan.copy(alpha = 0.9f), maxLines = 1)
          Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Rounded.Bolt, null, tint = powerColor, modifier = Modifier.size(10.dp))
            Text(item.powerCost.label, fontSize = 8.sp, fontFamily = FontFamily.Monospace, color = powerColor)
          }
        }
      }
    }
  }
}
