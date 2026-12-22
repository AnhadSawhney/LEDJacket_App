package com.ledjacket.app.model

import androidx.compose.runtime.Immutable
import androidx.compose.ui.graphics.Color
import kotlin.math.sqrt

enum class AudioSourceMode(val label: String) {
  DEMO("Demo"),
  MIC("Mic"),
  LOOPBACK("Loopback"),
  IDLE("Idle"),
}

enum class AutopilotLevel(val label: String) {
  OFF("Off"),
  MODULATE("Modulate"),
  SHUFFLE("Shuffle"),
  FULL("Full"),
}

enum class AutopilotRuleSet(val label: String) {
  SUBTLE("Subtle"),
  BALANCED("Balanced"),
  FESTIVAL("Festival"),
}

enum class LibrarySection(val label: String) {
  BASE("Base"),
  OVERLAYS("Overlays"),
  EFFECTS("Effects"),
  MUSIC_SHADERS("Music Shaders"),
  PIXEL_EXACT("Pixel-Exact"),
}

enum class LayerRole { BASE, OVERLAY, EFFECT }
enum class RenderSpace(val badge: String) { CANVAS("Canvas"), LED("LED") }
enum class ContentKind(val badge: String) { VIDEO("HAP"), SHADER("ISF"), PIXEL("Pixel"), EFFECT("FX") }
enum class PowerCost(val label: String, val wattsFactor: Float) {
  LOW("Low", 0.35f),
  MEDIUM("Med", 0.65f),
  HIGH("High", 0.95f),
}

enum class BlendModeOption(val label: String, val nativeId: Int) {
  NORMAL("Normal", 0),
  ADD("Add", 1),
  SCREEN("Screen", 2),
  MULTIPLY("Multiply", 3),
  LIGHTEN("Lighten", 4),
  DARKEN("Darken", 5),
  OVERLAY("Overlay", 6),
  DIFFERENCE("Diff", 7),
}

enum class KeyMode(val label: String, val nativeId: Int) {
  NONE("None", 0),
  LUMA("Luma Key", 1),
  CHROMA("Chroma Key", 2),
}

@Immutable
data class KeySettings(
  val mode: KeyMode = KeyMode.NONE,
  val threshold: Float = 0.16f,
  val softness: Float = 0.14f,
  val invert: Boolean = false,
  val keyColorArgb: Int = 0xFF00FF00.toInt(),
)

enum class IsfParamType { FLOAT, BOOL, LONG, COLOR }

@Immutable
data class IsfParamDef(
  val name: String,
  val label: String,
  val type: IsfParamType,
  val min: Float = 0f,
  val max: Float = 1f,
  val defaultFloat: Float = 0.5f,
  val defaultBool: Boolean = false,
  val defaultLong: Int = 0,
  val defaultColorArgb: Int = 0xFFFFFFFF.toInt(),
  val labels: List<String> = emptyList(),
  val values: List<Int> = emptyList(),
)

enum class ProjectionPreset(val label: String) {
  FRONT_BACK_MIRRORED("Mirrored"),
  WRAPAROUND("Wrap"),
  BACK_BILLBOARD("Billboard"),
  PER_PANEL("Per-Panel"),
}

enum class PreviewMode(val label: String) {
  AS_SENT("As Sent"),
  PRE_LIMIT("Pre-Limit"),
  CANVAS("16:9 Canvas"),
}

enum class HealthViewMode(val label: String) {
  DUAL("Dual"),
  TEMP("Temp"),
  POWER("Power"),
  VOLTAGE("Voltage"),
  CHAINS("Chains"),
}

enum class TestPattern(val label: String, val nativeId: Int) {
  OFF("Off", 0),
  RED("Red", 1),
  GREEN("Green", 2),
  BLUE("Blue", 3),
  WHITE_RAMP("White", 4),
  CHAINS("Bars", 5),
}

@Immutable
data class MusicSnapshot(
  val hopIndex: Long = 0L,
  val timeSeconds: Double = 0.0,
  val hopSeconds: Float = 0.01f,
  val signalPresent: Boolean = false,
  val rms: Float = 0f,
  val peak: Float = 0f,
  val loudnessLufs: Float = -60f,
  val loudnessNorm: Float = 0f,
  val stereoWidth: Float = 0f,
  val centroidHz: Float = 0f,
  val rolloffHz: Float = 0f,
  val flatness: Float = 0f,
  val brightness: Float = 0f,
  val onsetStrength: Float = 0f,
  val onsetEnvelope: Float = 0f,
  val kickEnvelope: Float = 0f,
  val kickFired: Boolean = false,
  val snareEnvelope: Float = 0f,
  val snareFired: Boolean = false,
  val hatEnvelope: Float = 0f,
  val hatFired: Boolean = false,
  val onsetRate: Float = 0f,
  val bpm: Float = 0f,
  val tempoConfidence: Float = 0f,
  val beatConfidence: Float = 0f,
  val beatPhase: Float = 0f,
  val barPhase: Float = 0f,
  val phrasePhase: Float = 0f,
  val beatPulse: Float = 0f,
  val beatInBar: Int = 0,
  val barInPhrase: Int = 0,
  val beatCount: Long = 0L,
  val barCount: Long = 0L,
  val beatFired: Boolean = false,
  val downbeatFired: Boolean = false,
  val keyRoot: Int = -1,
  val keyMinor: Boolean = false,
  val keyConfidence: Float = 0f,
  val energy: Float = 0f,
  val tension: Float = 0f,
  val release: Float = 0f,
  val releaseFired: Boolean = false,
  val novelty: Float = 0f,
  val cueRiser: Float = 0f,
  val cueCrescendo: Float = 0f,
  val cueBassDrop: Float = 0f,
  val cueDensity: Float = 0f,
  val neuralActive: Boolean = false,
  val sectionIndex: Int = 0,
  val dropProb: Float = 0f,
  val timeToDrop: Float = 32f,
  val hype: Float = 0f,
  // Tension model: beats until the next drop / section change (-1 = none in sight), and a 0..1 rise into the drop.
  val anticipationActive: Boolean = false,
  val beatsToDrop: Float = -1f,
  val dropConfidence: Float = 0f,
  val beatsToRelease: Float = -1f,
  val releaseConfidence: Float = 0f,
  val rise: Float = 0f,
  val spectrum: List<Float> = emptyList64,
  val chroma: List<Float> = emptyList12,
  val bands: List<Float> = emptyList7,
  val stemLevels: List<Float> = emptyList4,
  val sectionProbs: List<Float> = emptyList6,
  val futureMix: List<Float> = emptyList5,
) {
  val keyLabel: String
    get() {
      if (keyRoot !in 0..11) return "--"
      val names = arrayOf("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
      return "${names[keyRoot]}${if (keyMinor) "m" else ""}"
    }

  val sectionLabel: String
    get() = when (sectionIndex) {
      1 -> "INTRO"
      2 -> "BUILD"
      3 -> "DROP"
      4 -> "BREAK"
      5 -> "OUTRO"
      else -> if (signalPresent) "GROOVE" else "SILENCE"
    }

  companion object {
    val emptyList64 = List(64) { 0f }
    val emptyList12 = List(12) { 0f }
    val emptyList7 = List(7) { 0f }
    val emptyList4 = List(4) { 0f }
    val emptyList6 = List(6) { 0f }
    val emptyList5 = List(5) { 0f }
  }
}

@Immutable
data class HistoryPoint(
  val energy: Float,
  val tension: Float,
  val release: Float,
  val hype: Float,
  val beatMarker: Boolean = false,
  val dropMarker: Boolean = false,
)

@Immutable
data class LibraryItem(
  val id: String,
  val title: String,
  val subtitle: String,
  val section: LibrarySection,
  val role: LayerRole,
  val space: RenderSpace,
  val kind: ContentKind,
  val primaryColor: Color,
  val secondaryColor: Color,
  val accentColor: Color,
  val powerCost: PowerCost,
  val reactsTo: String,
  val beats: Int? = null,
  val isPlaceholder: Boolean = false,
  val defaultOpacity: Float = 1f,
  val defaultBlend: BlendModeOption = BlendModeOption.NORMAL,
  val defaultKey: KeySettings = KeySettings(),
  val engineKind: String = "isf",  // "clip" or "isf"
  val sourceFormat: String = "ISF 2.0",
  val params: List<IsfParamDef> = emptyList(),
  val compileError: String? = null,
)

@Immutable
data class LayerInstance(
  val itemId: String,
  val opacity: Float = 1f,
  val blendMode: BlendModeOption = BlendModeOption.NORMAL,
  val speed: Float = 1f,
  val pinned: Boolean = false,
  val keySettings: KeySettings = KeySettings(),
  val paramValues: Map<String, Float> = emptyMap(),
  val colorValues: Map<String, Int> = emptyMap(),
)

@Immutable
data class AutopilotDecision(
  val timestampText: String,
  val message: String,
)

@Immutable
data class PhoneStatus(
  val batteryPercent: Int = 82,
  val isCharging: Boolean = false,
  val thermalStatus: String = "Nominal",
  val thermalCode: Int = 0,
)

@Immutable
data class AppSettings(
  val audioSource: AudioSourceMode = AudioSourceMode.DEMO,
  val neuralModelEnabled: Boolean = true,
  val masterBrightness: Float = 0.88f,
  val gamma: Float = 2.2f,
  val powerBudgetWatts: Float = 180f,
  val projectionPreset: ProjectionPreset = ProjectionPreset.FRONT_BACK_MIRRORED,
  val previewMode: PreviewMode = PreviewMode.AS_SENT,
  val healthViewMode: HealthViewMode = HealthViewMode.DUAL,
  val testPattern: TestPattern = TestPattern.OFF,
  val blackout: Boolean = false,
  val autopilotLevel: AutopilotLevel = AutopilotLevel.MODULATE,
  val autopilotRuleSet: AutopilotRuleSet = AutopilotRuleSet.BALANCED,
  val autopilotIntensity: Float = 0.7f,
  val shuffleSections: Set<LibrarySection> = setOf(
    LibrarySection.BASE,
    LibrarySection.OVERLAYS,
    LibrarySection.MUSIC_SHADERS,
  ),
)

@Immutable
data class JacketTriangle(
  val index: Int,
  val nodeIndex: Int,
  val chainIndex: Int,
  val portLabel: String,
  val slot: Int,
  val isFront: Boolean,
  val panelName: String,
  val isUp: Boolean,
  val cx: Float,
  val cy: Float,
  val size: Float,
  val u: Float,
  val v: Float,
  val uid: String,
)

@Immutable
data class NodeTelemetrySim(
  val nodeIndex: Int,
  val uid: String,
  val portLabel: String,
  val slot: Int,
  val chainIndex: Int,
  val panelName: String,
  val tempC: Float,
  val voltageV: Float,
  val estWatts: Float,
  val crcErrors: Int,
  val sampleAgeMs: Int,
)

object SampleCatalog {
  val baseItems: List<LibraryItem> = listOf(
    // ---- Real 480p HAP Base Clips (re-encoded from D:\Documents-Unsynced\VJ Media DXV3) ----
    LibraryItem(
      id = "clip_hexagon_tunnel",
      title = "Hexagon Tunnel",
      subtitle = "848x480 HAP1 · Snappy",
      section = LibrarySection.BASE,
      role = LayerRole.BASE,
      space = RenderSpace.CANVAS,
      kind = ContentKind.VIDEO,
      primaryColor = Color(0xFF00E5FF),
      secondaryColor = Color(0xFF0A1226),
      accentColor = Color(0xFFFF2D78),
      powerCost = PowerCost.MEDIUM,
      reactsTo = "Beat speed",
      engineKind = "clip",
      sourceFormat = "HAP1",
    ),
    LibraryItem(
      id = "clip_tri_tunnel",
      title = "Tri Tunnel",
      subtitle = "848x480 HAP1 · Snappy",
      section = LibrarySection.BASE,
      role = LayerRole.BASE,
      space = RenderSpace.CANVAS,
      kind = ContentKind.VIDEO,
      primaryColor = Color(0xFF7C4DFF),
      secondaryColor = Color(0xFF080A1A),
      accentColor = Color(0xFF00E5FF),
      powerCost = PowerCost.MEDIUM,
      reactsTo = "Tempo",
      engineKind = "clip",
      sourceFormat = "HAP1",
    ),
    LibraryItem(
      id = "clip_mass_tunnel",
      title = "Mass Tunnel",
      subtitle = "848x480 HAP1 · Dark field",
      section = LibrarySection.BASE,
      role = LayerRole.BASE,
      space = RenderSpace.CANVAS,
      kind = ContentKind.VIDEO,
      primaryColor = Color(0xFF00E676),
      secondaryColor = Color(0xFF051411),
      accentColor = Color(0xFF18FFFF),
      powerCost = PowerCost.LOW,
      reactsTo = "Energy",
      engineKind = "clip",
      sourceFormat = "HAP1",
    ),
    LibraryItem(
      id = "clip_acid_man",
      title = "Acid Man",
      subtitle = "848x480 HAP1 · Crazy Artist",
      section = LibrarySection.BASE,
      role = LayerRole.BASE,
      space = RenderSpace.CANVAS,
      kind = ContentKind.VIDEO,
      primaryColor = Color(0xFFFF6D00),
      secondaryColor = Color(0xFF1A0900),
      accentColor = Color(0xFFFFD54F),
      powerCost = PowerCost.HIGH,
      reactsTo = "Beat speed",
      engineKind = "clip",
      sourceFormat = "HAP1",
    ),

    // ---- Real Overlays (HAP5 Alpha + Luma-Key HAP1 + ISF 2.0 alpha) ----
    LibraryItem(
      id = "ov_stars_alpha",
      title = "Stars Alpha",
      subtitle = "848x480 HAP5 · DXT5 Alpha",
      section = LibrarySection.OVERLAYS,
      role = LayerRole.OVERLAY,
      space = RenderSpace.CANVAS,
      kind = ContentKind.VIDEO,
      primaryColor = Color(0xFFFFFFFF),
      secondaryColor = Color(0xFF0E1320),
      accentColor = Color(0xFF00E5FF),
      powerCost = PowerCost.LOW,
      reactsTo = "Native alpha",
      defaultOpacity = 0.85f,
      defaultBlend = BlendModeOption.ADD,
      engineKind = "clip",
      sourceFormat = "HAP5 Alpha",
    ),
    LibraryItem(
      id = "ov_crt_grid",
      title = "CRT Grid Arrows",
      subtitle = "848x480 HAP1 · Luma Key",
      section = LibrarySection.OVERLAYS,
      role = LayerRole.OVERLAY,
      space = RenderSpace.CANVAS,
      kind = ContentKind.VIDEO,
      primaryColor = Color(0xFF76FF03),
      secondaryColor = Color(0xFF07120A),
      accentColor = Color(0xFF00E5FF),
      powerCost = PowerCost.LOW,
      reactsTo = "Luma key",
      defaultOpacity = 0.72f,
      defaultBlend = BlendModeOption.SCREEN,
      defaultKey = KeySettings(mode = KeyMode.LUMA, threshold = 0.14f, softness = 0.12f),
      engineKind = "clip",
      sourceFormat = "HAP1",
    ),
    LibraryItem(
      id = "ov_kick_grid",
      title = "Kick Flash Grid",
      subtitle = "ISF 2.0 · mu_kick, mu_snare",
      section = LibrarySection.OVERLAYS,
      role = LayerRole.OVERLAY,
      space = RenderSpace.CANVAS,
      kind = ContentKind.SHADER,
      primaryColor = Color(0xFF00E5FF),
      secondaryColor = Color(0xFF0A111F),
      accentColor = Color(0xFFFFFFFF),
      powerCost = PowerCost.LOW,
      reactsTo = "Kick + Snare",
      defaultOpacity = 0.65f,
      defaultBlend = BlendModeOption.ADD,
      engineKind = "isf",
      sourceFormat = "ISF 2.0",
    ),
    LibraryItem(
      id = "ov_vocal_shimmer",
      title = "Vocal Shimmer",
      subtitle = "ISF 2.0 · mu_vocals, mu_hat",
      section = LibrarySection.OVERLAYS,
      role = LayerRole.OVERLAY,
      space = RenderSpace.CANVAS,
      kind = ContentKind.SHADER,
      primaryColor = Color(0xFFFF4081),
      secondaryColor = Color(0xFF14081B),
      accentColor = Color(0xFFFFD740),
      powerCost = PowerCost.LOW,
      reactsTo = "Vocals + Hat",
      defaultOpacity = 0.75f,
      defaultBlend = BlendModeOption.SCREEN,
      engineKind = "isf",
      sourceFormat = "ISF 2.0",
    ),

    // ---- Real ISF 2.0 Video Effects ----
    LibraryItem(
      id = "fx_rgb_glitch",
      title = "RGB Glitch",
      subtitle = "ISF 2.0 · Chroma split + slice",
      section = LibrarySection.EFFECTS,
      role = LayerRole.EFFECT,
      space = RenderSpace.CANVAS,
      kind = ContentKind.EFFECT,
      primaryColor = Color(0xFFFF2D78),
      secondaryColor = Color(0xFF120814),
      accentColor = Color(0xFF00E5FF),
      powerCost = PowerCost.LOW,
      reactsTo = "Kick + Snare",
      defaultOpacity = 0.55f,
      engineKind = "isf",
      sourceFormat = "ISF 2.0 FX",
    ),
    LibraryItem(
      id = "fx_kaleidoscope",
      title = "Kaleidoscope",
      subtitle = "ISF 2.0 · Radial symmetry",
      section = LibrarySection.EFFECTS,
      role = LayerRole.EFFECT,
      space = RenderSpace.CANVAS,
      kind = ContentKind.EFFECT,
      primaryColor = Color(0xFF40C4FF),
      secondaryColor = Color(0xFF081421),
      accentColor = Color(0xFFFF2D78),
      powerCost = PowerCost.LOW,
      reactsTo = "Energy spin",
      defaultOpacity = 0.9f,
      engineKind = "isf",
      sourceFormat = "ISF 2.0 FX",
    ),
    LibraryItem(
      id = "fx_key_colorize",
      title = "Key Colorize",
      subtitle = "ISF 2.0 · Duotone / hue shift",
      section = LibrarySection.EFFECTS,
      role = LayerRole.EFFECT,
      space = RenderSpace.CANVAS,
      kind = ContentKind.EFFECT,
      primaryColor = Color(0xFFEA80FC),
      secondaryColor = Color(0xFF1A0E24),
      accentColor = Color(0xFF00E5FF),
      powerCost = PowerCost.LOW,
      reactsTo = "Key + Energy",
      defaultOpacity = 0.65f,
      engineKind = "isf",
      sourceFormat = "ISF 2.0 FX",
    ),
    LibraryItem(
      id = "fx_feedback_trails",
      title = "Feedback Trails",
      subtitle = "ISF 2.0 · Persistent buffer",
      section = LibrarySection.EFFECTS,
      role = LayerRole.EFFECT,
      space = RenderSpace.CANVAS,
      kind = ContentKind.EFFECT,
      primaryColor = Color(0xFF00BFA5),
      secondaryColor = Color(0xFF031412),
      accentColor = Color(0xFFB9F6CA),
      powerCost = PowerCost.LOW,
      reactsTo = "Kick zoom",
      defaultOpacity = 0.85f,
      engineKind = "isf",
      sourceFormat = "ISF 2.0 Multi",
    ),
    LibraryItem(
      id = "fx_strobe_vignette",
      title = "Strobe Vignette",
      subtitle = "ISF 2.0 · Beat shutter gate",
      section = LibrarySection.EFFECTS,
      role = LayerRole.EFFECT,
      space = RenderSpace.CANVAS,
      kind = ContentKind.EFFECT,
      primaryColor = Color(0xFFFFB300),
      secondaryColor = Color(0xFF141005),
      accentColor = Color(0xFFFFFFFF),
      powerCost = PowerCost.LOW,
      reactsTo = "Beat + Tension",
      defaultOpacity = 0.7f,
      engineKind = "isf",
      sourceFormat = "ISF 2.0 FX",
    ),
    LibraryItem(
      id = "fx_mosaic_pixelate",
      title = "LED Mosaic",
      subtitle = "ISF 2.0 · Dot matrix preview",
      section = LibrarySection.EFFECTS,
      role = LayerRole.EFFECT,
      space = RenderSpace.CANVAS,
      kind = ContentKind.EFFECT,
      primaryColor = Color(0xFF00E676),
      secondaryColor = Color(0xFF04140A),
      accentColor = Color(0xFF00E5FF),
      powerCost = PowerCost.LOW,
      reactsTo = "Bass size",
      defaultOpacity = 0.85f,
      engineKind = "isf",
      sourceFormat = "ISF 2.0 FX",
    ),

    // ---- Real ISF 2.0 Music Generators ----
    LibraryItem(
      id = "sh_beat_rings",
      title = "Beat Rings",
      subtitle = "ISF 2.0 · mu_kick, audioFFT",
      section = LibrarySection.MUSIC_SHADERS,
      role = LayerRole.BASE,
      space = RenderSpace.CANVAS,
      kind = ContentKind.SHADER,
      primaryColor = Color(0xFF00E5FF),
      secondaryColor = Color(0xFF080E18),
      accentColor = Color(0xFFFF2D78),
      powerCost = PowerCost.LOW,
      reactsTo = "Kick + FFT",
      engineKind = "isf",
      sourceFormat = "ISF 2.0",
    ),
    LibraryItem(
      id = "sh_spectrum_horizon",
      title = "Spectrum Horizon",
      subtitle = "ISF 2.0 · Synthwave FFT",
      section = LibrarySection.MUSIC_SHADERS,
      role = LayerRole.BASE,
      space = RenderSpace.CANVAS,
      kind = ContentKind.SHADER,
      primaryColor = Color(0xFFFF2D78),
      secondaryColor = Color(0xFF0D0814),
      accentColor = Color(0xFFFFB300),
      powerCost = PowerCost.MEDIUM,
      reactsTo = "FFT + Bass",
      engineKind = "isf",
      sourceFormat = "ISF 2.0",
    ),
    LibraryItem(
      id = "sh_bass_plasma",
      title = "Bass Plasma",
      subtitle = "ISF 2.0 · Domain warp",
      section = LibrarySection.MUSIC_SHADERS,
      role = LayerRole.BASE,
      space = RenderSpace.CANVAS,
      kind = ContentKind.SHADER,
      primaryColor = Color(0xFF651FFF),
      secondaryColor = Color(0xFF060612),
      accentColor = Color(0xFF00E5FF),
      powerCost = PowerCost.HIGH,
      reactsTo = "Bass + Bar",
      engineKind = "isf",
      sourceFormat = "ISF 2.0",
    ),
    LibraryItem(
      id = "sh_tension_vortex",
      title = "Tension Vortex",
      subtitle = "ISF 2.0 · Build & drop spiral",
      section = LibrarySection.MUSIC_SHADERS,
      role = LayerRole.BASE,
      space = RenderSpace.CANVAS,
      kind = ContentKind.SHADER,
      primaryColor = Color(0xFFFFB300),
      secondaryColor = Color(0xFF120B03),
      accentColor = Color(0xFF7C4DFF),
      powerCost = PowerCost.LOW,
      reactsTo = "Tension + Drop",
      engineKind = "isf",
      sourceFormat = "ISF 2.0",
    ),

    // ---- Pixel-Exact (jacket mapping comes later) ----
    LibraryItem(
      id = "px_triangle_wave",
      title = "Triangle Wave",
      subtitle = "Deferred · jacket mapping",
      section = LibrarySection.PIXEL_EXACT,
      role = LayerRole.BASE,
      space = RenderSpace.LED,
      kind = ContentKind.PIXEL,
      primaryColor = Color(0xFF00E676),
      secondaryColor = Color(0xFF041008),
      accentColor = Color(0xFF00E5FF),
      powerCost = PowerCost.LOW,
      reactsTo = "Bar + Kick",
      isPlaceholder = true,
      engineKind = "isf",
      sourceFormat = "Placeholder",
    ),
    LibraryItem(
      id = "px_chain_chase",
      title = "Chain Chase",
      subtitle = "Deferred · jacket mapping",
      section = LibrarySection.PIXEL_EXACT,
      role = LayerRole.BASE,
      space = RenderSpace.LED,
      kind = ContentKind.PIXEL,
      primaryColor = Color(0xFFFF5252),
      secondaryColor = Color(0xFF120506),
      accentColor = Color(0xFFFFD740),
      powerCost = PowerCost.LOW,
      reactsTo = "Beat + Hat",
      isPlaceholder = true,
      engineKind = "isf",
      sourceFormat = "Placeholder",
    ),
  )

  val items: List<LibraryItem> get() = baseItems
  fun find(id: String): LibraryItem? = baseItems.find { it.id == id }
}

/**
 * Generates a synthetic front + back triangular-node jacket layout for the Dashboard & Settings previews.
 */
object SyntheticJacketLayout {
  const val TOTAL_CHAINS = 12
  val triangles: List<JacketTriangle> by lazy { build() }
  val nodeCount: Int by lazy { (triangles.maxOfOrNull { it.nodeIndex } ?: -1) + 1 }

  private fun build(): List<JacketTriangle> {
    val result = mutableListOf<JacketTriangle>()
    val triSize = 0.056f
    val triH = triSize * (sqrt(3f) / 2f)
    var triIdx = 0

    fun addGrid(
      isFront: Boolean,
      panelName: String,
      originX: Float,
      originY: Float,
      rows: Int,
      cols: Int,
      chainBase: Int,
    ) {
      val stepX = triSize * 0.56f
      val stepY = triH * 1.06f
      for (r in 0 until rows) {
        for (c in 0 until cols) {
          val isUp = (r + c) % 2 == 0
          val cx = originX + c * stepX
          val cy = originY + r * stepY
          val chainIdx = (chainBase + (r / 2)) % TOTAL_CHAINS
          val portGroup = when {
            chainIdx < 4 -> "A"
            chainIdx < 8 -> "B"
            else -> "C"
          }
          val portNum = (chainIdx % 4) + 1
          val portLabel = "$portGroup$portNum"
          val nodeIdx = triIdx / 2
          val slot = (nodeIdx % 8)
          val localU = (c.toFloat() / (cols - 1).coerceAtLeast(1)).coerceIn(0f, 1f)
          val localV = (r.toFloat() / (rows - 1).coerceAtLeast(1)).coerceIn(0f, 1f)
          val uid = "%02X%04X9A3B%02X".format(chainIdx, nodeIdx, (nodeIdx * 37) and 0xFF)
          result += JacketTriangle(
            index = triIdx,
            nodeIndex = nodeIdx,
            chainIndex = chainIdx,
            portLabel = portLabel,
            slot = slot,
            isFront = isFront,
            panelName = panelName,
            isUp = isUp,
            cx = cx,
            cy = cy,
            size = triSize,
            u = localU,
            v = localV,
            uid = uid,
          )
          triIdx++
        }
      }
    }

    addGrid(isFront = true, panelName = "Front", originX = 0.145f, originY = 0.19f, rows = 10, cols = 8, chainBase = 0)
    for (i in result.indices) {
      val t = result[i]
      if (t.isFront && t.panelName == "Front") {
        val col = kotlin.math.round((t.cx - 0.145f) / (triSize * 0.56f)).toInt()
        result[i] = t.copy(cx = t.cx + if (col <= 3) -0.012f else 0.012f)
      }
    }
    addGrid(isFront = true, panelName = "L Sleeve", originX = 0.032f, originY = 0.23f, rows = 6, cols = 3, chainBase = 4)
    addGrid(isFront = true, panelName = "R Sleeve", originX = 0.402f, originY = 0.23f, rows = 6, cols = 3, chainBase = 5)
    addGrid(isFront = false, panelName = "Back", originX = 0.642f, originY = 0.19f, rows = 10, cols = 8, chainBase = 6)
    addGrid(isFront = false, panelName = "L Sleeve (B)", originX = 0.532f, originY = 0.23f, rows = 6, cols = 3, chainBase = 10)
    addGrid(isFront = false, panelName = "R Sleeve (B)", originX = 0.892f, originY = 0.23f, rows = 6, cols = 3, chainBase = 11)
    return result
  }
}
