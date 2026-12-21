package com.ledjacket.app.state

import android.app.Application
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.projection.MediaProjection
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.ledjacket.app.audio.AudioCaptureManager
import com.ledjacket.app.audio.MusicAnalyzerBridge
import com.ledjacket.app.engine.CompositorBridge
import com.ledjacket.app.engine.CompositorStats
import com.ledjacket.app.engine.ContentRepository
import com.ledjacket.app.model.AppSettings
import com.ledjacket.app.model.AudioSourceMode
import com.ledjacket.app.model.AutopilotDecision
import com.ledjacket.app.model.AutopilotLevel
import com.ledjacket.app.model.AutopilotRuleSet
import com.ledjacket.app.model.BlendModeOption
import com.ledjacket.app.model.HealthViewMode
import com.ledjacket.app.model.HistoryPoint
import com.ledjacket.app.model.KeyMode
import com.ledjacket.app.model.KeySettings
import com.ledjacket.app.model.LayerInstance
import com.ledjacket.app.model.LayerRole
import com.ledjacket.app.model.LibraryItem
import com.ledjacket.app.model.LibrarySection
import com.ledjacket.app.model.MusicSnapshot
import com.ledjacket.app.model.NodeTelemetrySim
import com.ledjacket.app.model.PhoneStatus
import com.ledjacket.app.model.PreviewMode
import com.ledjacket.app.model.ProjectionPreset
import com.ledjacket.app.model.SampleCatalog
import com.ledjacket.app.model.SyntheticJacketLayout
import com.ledjacket.app.model.TestPattern
import com.ledjacket.app.service.JacketForegroundService
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.sin

class JacketViewModel(application: Application) : AndroidViewModel(application) {

  private val analyzerBridge = MusicAnalyzerBridge(application, sampleRate = 48000.0)
  val compositorBridge = CompositorBridge()
  private val contentRepository = ContentRepository(application, compositorBridge)

  private val audioCapture = AudioCaptureManager(
    analyzer = analyzerBridge,
    onStatusMessage = { msg -> _audioStatusText.value = msg },
    onLoopbackRevoked = {
      viewModelScope.launch {
        _audioStatusText.value = "Loopback stopped — switched to Demo"
        setAudioSource(AudioSourceMode.DEMO)
      }
    },
  )

  private val _libraryItems = MutableStateFlow(SampleCatalog.baseItems)
  val libraryItems: StateFlow<List<LibraryItem>> = _libraryItems.asStateFlow()

  private val _contentStatusText = MutableStateFlow("Loading HAP & ISF...")
  val contentStatusText: StateFlow<String> = _contentStatusText.asStateFlow()

  private val _compositorStats = MutableStateFlow(CompositorStats())
  val compositorStats: StateFlow<CompositorStats> = _compositorStats.asStateFlow()

  private val _musicState = MutableStateFlow(MusicSnapshot())
  val musicState: StateFlow<MusicSnapshot> = _musicState.asStateFlow()

  private val _history = MutableStateFlow<List<HistoryPoint>>(emptyList())
  val history: StateFlow<List<HistoryPoint>> = _history.asStateFlow()

  private val _currentHistoryWatts = MutableStateFlow<List<Float>>(emptyList())
  val currentHistoryWatts: StateFlow<List<Float>> = _currentHistoryWatts.asStateFlow()

  private val _settings = MutableStateFlow(AppSettings())
  val settings: StateFlow<AppSettings> = _settings.asStateFlow()

  // Default stack showcases real 480p HAP video + HAP Alpha/ISF overlay + real ISF effect
  private val _activeBase = MutableStateFlow(
    LayerInstance(itemId = "clip_hexagon_tunnel", opacity = 1f, blendMode = BlendModeOption.NORMAL),
  )
  val activeBase: StateFlow<LayerInstance> = _activeBase.asStateFlow()

  private val _activeOverlays = MutableStateFlow(
    listOf(
      LayerInstance(itemId = "ov_kick_grid", opacity = 0.62f, blendMode = BlendModeOption.ADD),
      LayerInstance(itemId = "ov_stars_alpha", opacity = 0.78f, blendMode = BlendModeOption.SCREEN),
    ),
  )
  val activeOverlays: StateFlow<List<LayerInstance>> = _activeOverlays.asStateFlow()

  private val _activeEffects = MutableStateFlow(
    listOf(
      LayerInstance(
        itemId = "fx_rgb_glitch",
        opacity = 0.42f,
        paramValues = mapOf("amount" to 0.35f),
      ),
    ),
  )
  val activeEffects: StateFlow<List<LayerInstance>> = _activeEffects.asStateFlow()

  private val _decisions = MutableStateFlow(
    listOf(
      AutopilotDecision(nowText(), "Stack: Hexagon Tunnel (HAP1) + Kick Grid + Stars Alpha + RGB Glitch"),
    ),
  )
  val decisions: StateFlow<List<AutopilotDecision>> = _decisions.asStateFlow()

  private val _audioStatusText = MutableStateFlow("Starting Demo synth...")
  val audioStatusText: StateFlow<String> = _audioStatusText.asStateFlow()

  private val _modelStatusText = MutableStateFlow("Loading v3.ljnet...")
  val modelStatusText: StateFlow<String> = _modelStatusText.asStateFlow()

  private val _inputLevel = MutableStateFlow(0f)
  val inputLevel: StateFlow<Float> = _inputLevel.asStateFlow()

  private val _simulatedWatts = MutableStateFlow(0f)
  val simulatedWatts: StateFlow<Float> = _simulatedWatts.asStateFlow()

  private val _uiFps = MutableStateFlow(30)
  val uiFps: StateFlow<Int> = _uiFps.asStateFlow()

  private val _phoneStatus = MutableStateFlow(PhoneStatus())
  val phoneStatus: StateFlow<PhoneStatus> = _phoneStatus.asStateFlow()

  private val _selectedNodeIndex = MutableStateFlow<Int?>(null)
  val selectedNodeIndex: StateFlow<Int?> = _selectedNodeIndex.asStateFlow()

  private val _locatingNodeIndex = MutableStateFlow<Int?>(null)
  val locatingNodeIndex: StateFlow<Int?> = _locatingNodeIndex.asStateFlow()

  private val _tapTempoBpm = MutableStateFlow<Float?>(null)
  val tapTempoBpm: StateFlow<Float?> = _tapTempoBpm.asStateFlow()
  private val tapTimestampsNs = ArrayDeque<Long>()

  private val _nodeTelemetry = MutableStateFlow<List<NodeTelemetrySim>>(emptyList())
  val nodeTelemetry: StateFlow<List<NodeTelemetrySim>> = _nodeTelemetry.asStateFlow()

  private val _toastMessage = MutableStateFlow<String?>(null)
  val toastMessage: StateFlow<String?> = _toastMessage.asStateFlow()

  private var lastBarCount = -1L
  private var lastSectionIndex = -1
  private var frameCounter = 0
  private var fpsWindowStartNs = System.nanoTime()
  private var lastHistoryPushHop = -1L
  private var lastHealthTickMs = 0L

  init {
    JacketForegroundService.onBlackoutCallback = {
      viewModelScope.launch { toggleBlackout() }
    }

    analyzerBridge.loadBundledModel(enabled = _settings.value.neuralModelEnabled)
    _modelStatusText.value = analyzerBridge.modelStatusMessage
    compositorBridge.attachAnalyzer(analyzerBridge.rawHandle())
    audioCapture.start(AudioSourceMode.DEMO)
    logDecision("Initialized lj_music (${analyzerBridge.modelStatusMessage})")

    // Load bundled HAP .mov clips and ISF 2.0 .fs shaders on IO thread
    viewModelScope.launch(Dispatchers.IO) {
      val (items, status) = contentRepository.loadBundledCatalog()
      _libraryItems.value = items
      _contentStatusText.value = status
      pushSceneToCompositor()
      logDecision("Loaded $status")
    }

    updateNodeTelemetry(timeSec = 0.0, energy = 0.35f)
    startPollingLoop()
  }

  fun findItem(id: String): LibraryItem? = _libraryItems.value.find { it.id == id }

  fun importContentUri(uri: Uri) {
    viewModelScope.launch(Dispatchers.IO) {
      contentRepository.importFromUri(uri)
        .onSuccess { item ->
          _libraryItems.update { it + item }
          selectLibraryItem(item)
          showToast("Imported ${item.title} (${item.sourceFormat})")
          logDecision("Imported ${item.title} (${item.sourceFormat})")
        }
        .onFailure { err ->
          showToast(err.message ?: "Import failed")
        }
    }
  }

  private fun pushSceneToCompositor() {
    val itemsById = _libraryItems.value.associateBy { it.id }
    val s = _settings.value

    fun encodeLayer(l: LayerInstance): JSONObject {
      val item = itemsById[l.itemId]
      val o = JSONObject()
      o.put("id", l.itemId)
      o.put("kind", item?.engineKind ?: "isf")
      o.put("opacity", l.opacity.toDouble())
      o.put("speed", l.speed.toDouble())
      o.put("blendMode", l.blendMode.nativeId)
      o.put("keyMode", l.keySettings.mode.nativeId)
      o.put("keyThreshold", l.keySettings.threshold.toDouble())
      o.put("keySoftness", l.keySettings.softness.toDouble())
      o.put("keyInvert", l.keySettings.invert)

      val kc = l.keySettings.keyColorArgb
      val keyArr = JSONArray()
      keyArr.put(((kc shr 16) and 0xFF) / 255.0)
      keyArr.put(((kc shr 8) and 0xFF) / 255.0)
      keyArr.put((kc and 0xFF) / 255.0)
      o.put("keyColor", keyArr)

      val paramsObj = JSONObject()
      l.paramValues.forEach { (k, v) -> paramsObj.put(k, v.toDouble()) }
      o.put("params", paramsObj)

      val colorsObj = JSONObject()
      l.colorValues.forEach { (k, argb) ->
        val ca = JSONArray()
        ca.put(((argb shr 16) and 0xFF) / 255.0)
        ca.put(((argb shr 8) and 0xFF) / 255.0)
        ca.put((argb and 0xFF) / 255.0)
        ca.put(((argb shr 24) and 0xFF) / 255.0)
        colorsObj.put(k, ca)
      }
      o.put("colors", colorsObj)
      return o
    }

    val root = JSONObject()
    root.put("base", encodeLayer(_activeBase.value))
    val ovArr = JSONArray()
    _activeOverlays.value.forEach { ovArr.put(encodeLayer(it)) }
    root.put("overlays", ovArr)
    val fxArr = JSONArray()
    _activeEffects.value.forEach { fxArr.put(encodeLayer(it)) }
    root.put("effects", fxArr)
    root.put("brightness", s.masterBrightness.toDouble())
    root.put("gamma", s.gamma.toDouble())
    root.put("blackout", s.blackout)
    root.put("testPattern", s.testPattern.nativeId)
    root.put("autopilotModulate", s.autopilotLevel != AutopilotLevel.OFF)

    compositorBridge.setSceneJson(root.toString())
  }

  private fun startPollingLoop() {
    viewModelScope.launch(Dispatchers.Default) {
      while (isActive) {
        val snap = analyzerBridge.readSnapshot()
        _musicState.value = snap
        _inputLevel.value = audioCapture.inputLevelRms
        _compositorStats.value = compositorBridge.readStats()

        val nowNs = System.nanoTime()
        frameCounter++
        if (nowNs - fpsWindowStartNs >= 1_000_000_000L) {
          _uiFps.value = frameCounter.coerceIn(1, 120)
          frameCounter = 0
          fpsWindowStartNs = nowNs
          _phoneStatus.value = readPhoneStatus()
        }

        val s = _settings.value
        val baseItem = findItem(_activeBase.value.itemId)
        val baseFactor = baseItem?.powerCost?.wattsFactor ?: 0.5f
        val overlayExtra = _activeOverlays.value.sumOf { (it.opacity * 0.14) }.toFloat()
        val rawWatts = if (s.blackout) {
          1.8f
        } else {
          val dynamic = (0.35f + 0.45f * snap.energy + 0.35f * snap.kickEnvelope)
          val patternBoost = when (s.testPattern) {
            TestPattern.OFF -> 1f
            TestPattern.WHITE_RAMP -> 1.45f
            else -> 0.85f
          }
          (baseFactor * 145f + overlayExtra * 110f) * s.masterBrightness * dynamic * patternBoost
        }
        val cappedWatts = if (s.previewMode == PreviewMode.AS_SENT) {
          rawWatts.coerceAtMost(s.powerBudgetWatts)
        } else {
          rawWatts
        }
        _simulatedWatts.value = cappedWatts

        if (snap.hopIndex != lastHistoryPushHop && (snap.hopIndex - lastHistoryPushHop >= 8 || lastHistoryPushHop < 0)) {
          lastHistoryPushHop = snap.hopIndex
          _history.update { list ->
            val next = list + HistoryPoint(
              energy = snap.energy,
              tension = snap.tension,
              release = snap.release,
              hype = (snap.hype / 1.5f).coerceIn(0f, 1f),
              beatMarker = snap.beatFired || snap.beatPhase < 0.18f,
              dropMarker = snap.releaseFired || snap.dropProb > 0.55f,
            )
            if (next.size > 120) next.drop(next.size - 120) else next
          }
          _currentHistoryWatts.update { list ->
            val next = list + cappedWatts
            if (next.size > 60) next.drop(next.size - 60) else next
          }
        }

        val nowMs = System.currentTimeMillis()
        if (nowMs - lastHealthTickMs >= 500L) {
          lastHealthTickMs = nowMs
          updateNodeTelemetry(snap.timeSeconds, if (s.blackout) 0.05f else snap.energy)
        }

        maybeRunAutopilot(snap)
        delay(33L)
      }
    }
  }

  private fun maybeRunAutopilot(snap: MusicSnapshot) {
    val s = _settings.value
    if (s.autopilotLevel == AutopilotLevel.OFF || s.autopilotLevel == AutopilotLevel.MODULATE) {
      lastBarCount = snap.barCount
      lastSectionIndex = snap.sectionIndex
      return
    }
    if (!snap.signalPresent) return

    val barChanged = snap.barCount != lastBarCount && snap.barCount > 0L
    val sectionChanged = snap.sectionIndex != lastSectionIndex && snap.neuralActive
    if (!barChanged && !sectionChanged) return

    lastBarCount = snap.barCount
    lastSectionIndex = snap.sectionIndex

    val shouldCutBase = when (s.autopilotRuleSet) {
      AutopilotRuleSet.SUBTLE -> sectionChanged || (snap.barCount % 16L == 0L)
      AutopilotRuleSet.BALANCED -> sectionChanged || (snap.barCount % 8L == 0L)
      AutopilotRuleSet.FESTIVAL -> sectionChanged || (snap.barCount % 4L == 0L)
    }

    if (shouldCutBase && !_activeBase.value.pinned) {
      val candidates = _libraryItems.value.filter { item ->
        item.role == LayerRole.BASE && !item.isPlaceholder && item.compileError == null && (
          s.autopilotLevel == AutopilotLevel.FULL ||
            item.section in s.shuffleSections
          )
      }
      if (candidates.size > 1) {
        val currentIdx = candidates.indexOfFirst { it.id == _activeBase.value.itemId }
        val next = candidates[(currentIdx + 1) % candidates.size]
        _activeBase.value = LayerInstance(itemId = next.id, opacity = 1f, blendMode = BlendModeOption.NORMAL)
        pushSceneToCompositor()
        logDecision("Bar ${snap.barCount} (${snap.sectionLabel}) → Base: ${next.title}")
      }
    }
  }

  private fun updateNodeTelemetry(timeSec: Double, energy: Float) {
    val brightness = _settings.value.masterBrightness
    val triangles = SyntheticJacketLayout.triangles
    val seen = HashSet<Int>()
    val out = ArrayList<NodeTelemetrySim>(SyntheticJacketLayout.nodeCount)
    for (tri in triangles) {
      if (!seen.add(tri.nodeIndex)) continue
      val hotWave = 0.5f + 0.5f * sin(timeSec * 0.25 + tri.nodeIndex * 0.42).toFloat()
      val chainDrop = tri.slot * 0.055f
      val estWatts = ((0.6f + 2.8f * energy * brightness) * (0.65f + 0.7f * hotWave))
        .coerceIn(0.2f, 5.5f)
      val tempC = (28f + estWatts * 6.5f + hotWave * 4.5f).coerceIn(25f, 68f)
      val voltageV = (4.98f - chainDrop - estWatts * 0.04f).coerceIn(3.9f, 5.05f)
      out += NodeTelemetrySim(
        nodeIndex = tri.nodeIndex,
        uid = tri.uid,
        portLabel = tri.portLabel,
        slot = tri.slot,
        chainIndex = tri.chainIndex,
        panelName = tri.panelName,
        tempC = tempC,
        voltageV = voltageV,
        estWatts = estWatts,
        crcErrors = if (tri.nodeIndex == 17) 2 else 0,
        sampleAgeMs = ((tri.nodeIndex * 180 + (timeSec * 1000).toInt()) % 1400),
      )
    }
    _nodeTelemetry.value = out
  }

  // ---- Audio actions ------------------------------------------------------------------

  fun setAudioSource(mode: AudioSourceMode, projection: MediaProjection? = null) {
    _settings.update { it.copy(audioSource = mode) }
    audioCapture.start(mode, projection)
    logDecision("Audio source → ${mode.label}")
    if (mode == AudioSourceMode.MIC || mode == AudioSourceMode.LOOPBACK) {
      JacketForegroundService.startOrUpdate(
        context = getApplication(),
        source = mode.label,
        bpm = _musicState.value.bpm,
        hasProjection = projection != null,
      )
    } else {
      JacketForegroundService.stop(getApplication())
    }
  }

  fun setNeuralModelEnabled(enabled: Boolean) {
    _settings.update { it.copy(neuralModelEnabled = enabled) }
    val currentSource = _settings.value.audioSource
    audioCapture.stop()
    analyzerBridge.recreate(enableModel = enabled)
    compositorBridge.attachAnalyzer(analyzerBridge.rawHandle())
    _modelStatusText.value = analyzerBridge.modelStatusMessage
    if (currentSource == AudioSourceMode.DEMO || currentSource == AudioSourceMode.MIC) {
      audioCapture.start(currentSource)
    }
    logDecision("Neural model ${if (enabled) "enabled (${analyzerBridge.modelStatusMessage})" else "disabled (DSP only)"}")
  }

  fun resetAnalyzer() {
    analyzerBridge.reset()
    _history.value = emptyList()
    _tapTempoBpm.value = null
    tapTimestampsNs.clear()
    logDecision("Analyzer state reset")
  }

  fun nudgeTempo(factor: Double) {
    analyzerBridge.nudgeTempo(factor)
    logDecision("Tempo nudged ×${if (factor > 1.0) "2" else "0.5"}")
  }

  fun tapTempo() {
    val now = System.nanoTime()
    if (tapTimestampsNs.isNotEmpty() && now - tapTimestampsNs.last() > 2_500_000_000L) {
      tapTimestampsNs.clear()
    }
    tapTimestampsNs.addLast(now)
    while (tapTimestampsNs.size > 6) tapTimestampsNs.removeFirst()
    if (tapTimestampsNs.size >= 2) {
      val intervals = mutableListOf<Double>()
      val list = tapTimestampsNs.toList()
      for (i in 1 until list.size) intervals += (list[i] - list[i - 1]) / 1e9
      val avg = intervals.average()
      if (avg > 0.25 && avg < 1.5) _tapTempoBpm.value = (60.0 / avg).toFloat()
    }
  }

  // ---- Library & Stack actions --------------------------------------------------------

  fun selectLibraryItem(item: LibraryItem) {
    if (item.compileError != null) {
      showToast("Error: ${item.compileError}")
      return
    }
    if (item.isPlaceholder) {
      showToast("${item.title}: deferred until jacket mapping")
      return
    }
    when (item.role) {
      LayerRole.BASE -> {
        _activeBase.value = LayerInstance(
          itemId = item.id,
          opacity = 1f,
          blendMode = BlendModeOption.NORMAL,
        )
        logDecision("Base → ${item.title}")
      }
      LayerRole.OVERLAY -> {
        _activeOverlays.update { current ->
          if (current.any { it.itemId == item.id }) {
            logDecision("Removed overlay: ${item.title}")
            current.filterNot { it.itemId == item.id }
          } else {
            logDecision("Added overlay: ${item.title}")
            (current + LayerInstance(
              itemId = item.id,
              opacity = item.defaultOpacity,
              blendMode = item.defaultBlend,
              keySettings = item.defaultKey,
            )).takeLast(4)
          }
        }
      }
      LayerRole.EFFECT -> {
        _activeEffects.update { current ->
          if (current.any { it.itemId == item.id }) {
            logDecision("Removed effect: ${item.title}")
            current.filterNot { it.itemId == item.id }
          } else {
            logDecision("Added effect: ${item.title}")
            (current + LayerInstance(itemId = item.id, opacity = item.defaultOpacity)).takeLast(4)
          }
        }
      }
    }
    pushSceneToCompositor()
  }

  fun updateLayer(updated: LayerInstance) {
    val item = findItem(updated.itemId) ?: return
    when (item.role) {
      LayerRole.BASE -> _activeBase.value = updated
      LayerRole.OVERLAY -> _activeOverlays.update { list -> list.map { if (it.itemId == updated.itemId) updated else it } }
      LayerRole.EFFECT -> _activeEffects.update { list -> list.map { if (it.itemId == updated.itemId) updated else it } }
    }
    pushSceneToCompositor()
  }

  fun moveLayer(itemId: String, delta: Int) {
    val item = findItem(itemId) ?: return
    fun reorder(list: List<LayerInstance>): List<LayerInstance> {
      val idx = list.indexOfFirst { it.itemId == itemId }
      if (idx < 0) return list
      val target = (idx + delta).coerceIn(0, list.lastIndex)
      if (target == idx) return list
      val m = list.toMutableList()
      val moved = m.removeAt(idx)
      m.add(target, moved)
      return m
    }
    when (item.role) {
      LayerRole.OVERLAY -> _activeOverlays.update(::reorder)
      LayerRole.EFFECT -> _activeEffects.update(::reorder)
      LayerRole.BASE -> return
    }
    pushSceneToCompositor()
  }

  fun removeLayer(itemId: String) {
    val item = findItem(itemId) ?: return
    when (item.role) {
      LayerRole.BASE -> showToast("Keep one Base layer active")
      LayerRole.OVERLAY -> _activeOverlays.update { it.filterNot { l -> l.itemId == itemId } }
      LayerRole.EFFECT -> _activeEffects.update { it.filterNot { l -> l.itemId == itemId } }
    }
    pushSceneToCompositor()
  }

  fun setAutopilotLevel(level: AutopilotLevel) {
    _settings.update { it.copy(autopilotLevel = level) }
    pushSceneToCompositor()
    logDecision("Autopilot → ${level.label}")
  }

  fun setAutopilotRuleSet(ruleSet: AutopilotRuleSet) {
    _settings.update { it.copy(autopilotRuleSet = ruleSet) }
    logDecision("Rule set → ${ruleSet.label}")
  }

  fun setAutopilotIntensity(value: Float) {
    _settings.update { it.copy(autopilotIntensity = value.coerceIn(0f, 1f)) }
  }

  fun toggleShuffleSection(section: LibrarySection) {
    _settings.update { s ->
      val next = s.shuffleSections.toMutableSet()
      if (!next.add(section)) next.remove(section)
      s.copy(shuffleSections = next)
    }
  }

  // ---- Output / Settings actions ------------------------------------------------------

  fun setMasterBrightness(value: Float) {
    _settings.update { it.copy(masterBrightness = value.coerceIn(0.05f, 1f)) }
    pushSceneToCompositor()
  }

  fun setGamma(value: Float) {
    _settings.update { it.copy(gamma = value.coerceIn(1.4f, 3.0f)) }
    pushSceneToCompositor()
  }

  fun setPowerBudgetWatts(watts: Float) {
    _settings.update { it.copy(powerBudgetWatts = watts.coerceIn(20f, 300f)) }
  }

  fun setProjectionPreset(preset: ProjectionPreset) {
    _settings.update { it.copy(projectionPreset = preset) }
  }

  fun setPreviewMode(mode: PreviewMode) {
    _settings.update { it.copy(previewMode = mode) }
  }

  fun setHealthViewMode(mode: HealthViewMode) {
    _settings.update { it.copy(healthViewMode = mode) }
  }

  fun setTestPattern(pattern: TestPattern) {
    _settings.update { it.copy(testPattern = pattern, blackout = false) }
    pushSceneToCompositor()
    if (pattern != TestPattern.OFF) logDecision("Test pattern → ${pattern.label}")
  }

  fun toggleBlackout() {
    _settings.update { it.copy(blackout = !it.blackout) }
    pushSceneToCompositor()
    logDecision(if (_settings.value.blackout) "BLACKOUT engaged" else "Output restored")
  }

  fun selectNode(nodeIndex: Int?) {
    _selectedNodeIndex.value = nodeIndex
  }

  fun locateNode(nodeIndex: Int) {
    _locatingNodeIndex.value = nodeIndex
    showToast("Locating Node #$nodeIndex on preview (simulated)")
    viewModelScope.launch {
      delay(3000L)
      if (_locatingNodeIndex.value == nodeIndex) _locatingNodeIndex.value = null
    }
  }

  fun showToast(message: String) {
    _toastMessage.value = message
  }

  fun clearToast() {
    _toastMessage.value = null
  }

  private fun logDecision(message: String) {
    _decisions.update { (listOf(AutopilotDecision(nowText(), message)) + it).take(8) }
  }

  private fun nowText(): String =
    SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())

  private fun readPhoneStatus(): PhoneStatus {
    val ctx = getApplication<Application>()
    val batIntent = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
    val level = batIntent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
    val scale = batIntent?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
    val pct = if (level >= 0 && scale > 0) (level * 100) / scale else 100
    val status = batIntent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
    val charging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
      status == BatteryManager.BATTERY_STATUS_FULL

    val pm = ctx.getSystemService(Context.POWER_SERVICE) as PowerManager
    val code = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) pm.currentThermalStatus else 0
    val thermalName = when (code) {
      PowerManager.THERMAL_STATUS_NONE -> "Nominal"
      PowerManager.THERMAL_STATUS_LIGHT -> "Warm"
      PowerManager.THERMAL_STATUS_MODERATE -> "Moderate"
      PowerManager.THERMAL_STATUS_SEVERE -> "Severe"
      PowerManager.THERMAL_STATUS_CRITICAL -> "Critical"
      PowerManager.THERMAL_STATUS_EMERGENCY -> "Emergency"
      PowerManager.THERMAL_STATUS_SHUTDOWN -> "Shutdown"
      else -> "Nominal"
    }
    return PhoneStatus(
      batteryPercent = pct,
      isCharging = charging,
      thermalStatus = thermalName,
      thermalCode = code,
    )
  }

  override fun onCleared() {
    super.onCleared()
    JacketForegroundService.onBlackoutCallback = null
    audioCapture.stop()
    JacketForegroundService.stop(getApplication())
    compositorBridge.close()
    analyzerBridge.close()
  }
}
