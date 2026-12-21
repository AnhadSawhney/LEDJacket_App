package com.ledjacket.app.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Dashboard
import androidx.compose.material.icons.rounded.GridView
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.ledjacket.app.model.AudioSourceMode
import com.ledjacket.app.state.JacketViewModel
import com.ledjacket.app.ui.dashboard.DashboardScreen
import com.ledjacket.app.ui.library.LibraryScreen
import com.ledjacket.app.ui.settings.SettingsScreen
import com.ledjacket.app.ui.theme.LjColors
import kotlinx.coroutines.launch

@Composable
fun MainScreen(
  viewModel: JacketViewModel,
  onRequestAudioSource: (AudioSourceMode) -> Unit,
  onImportContent: () -> Unit,
) {
  val libraryItems by viewModel.libraryItems.collectAsStateWithLifecycle()
  val compositorStats by viewModel.compositorStats.collectAsStateWithLifecycle()
  val contentStatusText by viewModel.contentStatusText.collectAsStateWithLifecycle()
  val music by viewModel.musicState.collectAsStateWithLifecycle()
  val history by viewModel.history.collectAsStateWithLifecycle()
  val currentHistoryWatts by viewModel.currentHistoryWatts.collectAsStateWithLifecycle()
  val settings by viewModel.settings.collectAsStateWithLifecycle()
  val activeBase by viewModel.activeBase.collectAsStateWithLifecycle()
  val activeOverlays by viewModel.activeOverlays.collectAsStateWithLifecycle()
  val activeEffects by viewModel.activeEffects.collectAsStateWithLifecycle()
  val decisions by viewModel.decisions.collectAsStateWithLifecycle()
  val audioStatusText by viewModel.audioStatusText.collectAsStateWithLifecycle()
  val modelStatusText by viewModel.modelStatusText.collectAsStateWithLifecycle()
  val inputLevel by viewModel.inputLevel.collectAsStateWithLifecycle()
  val simulatedWatts by viewModel.simulatedWatts.collectAsStateWithLifecycle()
  val uiFps by viewModel.uiFps.collectAsStateWithLifecycle()
  val phoneStatus by viewModel.phoneStatus.collectAsStateWithLifecycle()
  val nodeTelemetry by viewModel.nodeTelemetry.collectAsStateWithLifecycle()
  val selectedNodeIndex by viewModel.selectedNodeIndex.collectAsStateWithLifecycle()
  val locatingNodeIndex by viewModel.locatingNodeIndex.collectAsStateWithLifecycle()
  val tapTempoBpm by viewModel.tapTempoBpm.collectAsStateWithLifecycle()
  val toastMessage by viewModel.toastMessage.collectAsStateWithLifecycle()

  // Start on Library (page 0) so the live 16:9 GLES3 HAP + ISF compositor is front and center.
  val pagerState = rememberPagerState(initialPage = 0, pageCount = { 3 })
  val scope = rememberCoroutineScope()
  val snackbarHostState = remember { SnackbarHostState() }

  LaunchedEffect(toastMessage) {
    val msg = toastMessage ?: return@LaunchedEffect
    snackbarHostState.showSnackbar(msg)
    viewModel.clearToast()
  }

  Scaffold(
    containerColor = LjColors.Bg,
    snackbarHost = { SnackbarHost(snackbarHostState) },
    topBar = {
      // Persistent one-line status strip (tapping jumps to Settings & Debug)
      Row(
        modifier = Modifier
          .fillMaxWidth()
          .background(LjColors.Surface)
          .statusBarsPadding()
          .clickable { scope.launch { pagerState.animateScrollToPage(2) } }
          .padding(horizontal = 12.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween,
      ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
          Box(
            modifier = Modifier
              .size(8.dp)
              .clip(CircleShape)
              .background(if (settings.blackout) LjColors.Red else LjColors.Amber),
          )
          Text(
            text = if (settings.blackout) "BLACKOUT" else "PREVIEW · NO USB",
            fontSize = 10.sp,
            fontFamily = FontFamily.Monospace,
            fontWeight = FontWeight.Bold,
            color = if (settings.blackout) LjColors.Red else LjColors.Amber,
          )
        }

        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
          StatusChip("${simulatedWatts.toInt()}W")
          StatusChip("${uiFps}fps")
          Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier
              .clip(RoundedCornerShape(5.dp))
              .background(LjColors.SurfaceElevated)
              .border(1.dp, LjColors.Border, RoundedCornerShape(5.dp))
              .padding(horizontal = 6.dp, vertical = 2.dp),
          ) {
            Box(
              modifier = Modifier
                .size(6.dp)
                .clip(CircleShape)
                .background(
                  when {
                    !music.signalPresent -> LjColors.TextMuted
                    music.beatPulse > 0.55f -> LjColors.Magenta
                    else -> LjColors.Green
                  },
                ),
            )
            Spacer(Modifier.width(4.dp))
            Text(
              text = "${settings.audioSource.label} ${if (music.bpm > 1f) "${music.bpm.toInt()}" else "--"}",
              fontSize = 9.sp,
              fontFamily = FontFamily.Monospace,
              color = LjColors.TextPrimary,
            )
          }
        }
      }
    },
    bottomBar = {
      NavigationBar(
        containerColor = LjColors.Surface,
        tonalElevation = 0.dp,
        modifier = Modifier.navigationBarsPadding(),
      ) {
        val navColors = NavigationBarItemDefaults.colors(
          selectedIconColor = LjColors.Cyan,
          selectedTextColor = LjColors.Cyan,
          indicatorColor = LjColors.Cyan.copy(alpha = 0.14f),
          unselectedIconColor = LjColors.TextSecondary,
          unselectedTextColor = LjColors.TextSecondary,
        )
        NavigationBarItem(
          selected = pagerState.currentPage == 0,
          onClick = { scope.launch { pagerState.animateScrollToPage(0) } },
          icon = { Icon(Icons.Rounded.GridView, contentDescription = "Library") },
          label = { Text("Library", fontSize = 11.sp) },
          colors = navColors,
        )
        NavigationBarItem(
          selected = pagerState.currentPage == 1,
          onClick = { scope.launch { pagerState.animateScrollToPage(1) } },
          icon = { Icon(Icons.Rounded.Dashboard, contentDescription = "Dashboard") },
          label = { Text("Dashboard", fontSize = 11.sp) },
          colors = navColors,
        )
        NavigationBarItem(
          selected = pagerState.currentPage == 2,
          onClick = { scope.launch { pagerState.animateScrollToPage(2) } },
          icon = { Icon(Icons.Rounded.Tune, contentDescription = "Settings") },
          label = { Text("Settings", fontSize = 11.sp) },
          colors = navColors,
        )
      }
    },
  ) { innerPadding ->
    HorizontalPager(
      state = pagerState,
      modifier = Modifier
        .fillMaxSize()
        .padding(innerPadding),
    ) { page ->
      when (page) {
        0 -> LibraryScreen(
          items = libraryItems,
          activeBase = activeBase,
          activeOverlays = activeOverlays,
          activeEffects = activeEffects,
          settings = settings,
          music = music,
          compositor = viewModel.compositorBridge,
          compositorStats = compositorStats,
          contentStatus = contentStatusText,
          onSelectItem = viewModel::selectLibraryItem,
          onUpdateLayer = viewModel::updateLayer,
          onMoveLayer = viewModel::moveLayer,
          onRemoveLayer = viewModel::removeLayer,
          onSetAutopilotLevel = viewModel::setAutopilotLevel,
          onToggleShuffleSection = viewModel::toggleShuffleSection,
          onToggleBlackout = viewModel::toggleBlackout,
          onImportClick = onImportContent,
        )
        1 -> DashboardScreen(
          music = music,
          history = history,
          settings = settings,
          activeBase = activeBase,
          activeOverlays = activeOverlays,
          activeEffects = activeEffects,
          decisions = decisions,
          audioStatusText = audioStatusText,
          modelStatusText = modelStatusText,
          inputLevel = inputLevel,
          tapTempoBpm = tapTempoBpm,
          locatingNodeIndex = locatingNodeIndex,
          onRequestAudioSource = onRequestAudioSource,
          onTapTempo = viewModel::tapTempo,
          onNudgeTempo = viewModel::nudgeTempo,
          onSetPreviewMode = viewModel::setPreviewMode,
          onToggleBlackout = viewModel::toggleBlackout,
        )
        2 -> SettingsScreen(
          settings = settings,
          music = music,
          phoneStatus = phoneStatus,
          simulatedWatts = simulatedWatts,
          currentHistoryWatts = currentHistoryWatts,
          nodeTelemetry = nodeTelemetry,
          selectedNodeIndex = selectedNodeIndex,
          modelStatusText = modelStatusText,
          onSetHealthViewMode = viewModel::setHealthViewMode,
          onSelectNode = viewModel::selectNode,
          onLocateNode = { idx ->
            viewModel.locateNode(idx)
            scope.launch { pagerState.animateScrollToPage(1) }
          },
          onSetMasterBrightness = viewModel::setMasterBrightness,
          onSetGamma = viewModel::setGamma,
          onSetPowerBudgetWatts = viewModel::setPowerBudgetWatts,
          onSetProjectionPreset = viewModel::setProjectionPreset,
          onRequestAudioSource = onRequestAudioSource,
          onSetNeuralModelEnabled = viewModel::setNeuralModelEnabled,
          onResetAnalyzer = viewModel::resetAnalyzer,
          onSetAutopilotRuleSet = viewModel::setAutopilotRuleSet,
          onSetAutopilotIntensity = viewModel::setAutopilotIntensity,
          onSetTestPattern = viewModel::setTestPattern,
        )
      }
    }
  }
}

@Composable
private fun StatusChip(text: String) {
  Text(
    text = text,
    fontSize = 9.sp,
    fontFamily = FontFamily.Monospace,
    color = LjColors.TextSecondary,
  )
}
