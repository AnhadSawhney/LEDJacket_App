package com.ledjacket.app.engine

import android.content.Context
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Log
import androidx.compose.ui.graphics.Color
import com.ledjacket.app.model.BlendModeOption
import com.ledjacket.app.model.ContentKind
import com.ledjacket.app.model.IsfParamDef
import com.ledjacket.app.model.IsfParamType
import com.ledjacket.app.model.LayerRole
import com.ledjacket.app.model.LibraryItem
import com.ledjacket.app.model.LibrarySection
import com.ledjacket.app.model.PowerCost
import com.ledjacket.app.model.RenderSpace
import com.ledjacket.app.model.SampleCatalog
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream

/**
 * Extracts bundled HAP .mov clips and ISF 2.0 .fs shaders to internal storage,
 * registers them with the native GLES3 compositor, and supports SAF user imports.
 */
class ContentRepository(
  private val context: Context,
  private val compositor: CompositorBridge,
) {
  private val bundledClips = mapOf(
    "clip_hexagon_tunnel" to "content/clips/hexagon_tunnel.mov",
    "clip_tri_tunnel" to "content/clips/tri_tunnel.mov",
    "clip_mass_tunnel" to "content/clips/mass_tunnel.mov",
    "clip_acid_man" to "content/clips/acid_man.mov",
    "ov_stars_alpha" to "content/clips/stars_alpha.mov",
    "ov_crt_grid" to "content/clips/crt_grid.mov",
  )

  private val bundledShaders = mapOf(
    "sh_beat_rings" to "content/isf/generators/beat_rings.fs",
    "sh_spectrum_horizon" to "content/isf/generators/spectrum_horizon.fs",
    "sh_bass_plasma" to "content/isf/generators/bass_plasma.fs",
    "sh_tension_vortex" to "content/isf/generators/tension_vortex.fs",
    "ov_kick_grid" to "content/isf/overlays/kick_flash_grid.fs",
    "ov_vocal_shimmer" to "content/isf/overlays/vocal_shimmer.fs",
    "fx_rgb_glitch" to "content/isf/effects/rgb_glitch.fs",
    "fx_kaleidoscope" to "content/isf/effects/kaleidoscope.fs",
    "fx_key_colorize" to "content/isf/effects/key_colorize.fs",
    "fx_feedback_trails" to "content/isf/effects/feedback_trails.fs",
    "fx_strobe_vignette" to "content/isf/effects/strobe_vignette.fs",
    "fx_mosaic_pixelate" to "content/isf/effects/mosaic_pixelate.fs",
  )

  fun loadBundledCatalog(): Pair<List<LibraryItem>, String> {
    var clipsOk = 0
    var shadersOk = 0
    var shaderErrors = 0

    val updated = SampleCatalog.baseItems.map { item ->
      val clipAsset = bundledClips[item.id]
      val shaderAsset = bundledShaders[item.id]
      when {
        clipAsset != null -> {
          val file = extractAsset(clipAsset)
          val resJson = compositor.registerClip(item.id, file.absolutePath)
          val obj = runCatching { JSONObject(resJson) }.getOrNull()
          if (obj?.optBoolean("ok") == true) {
            clipsOk++
            val fmt = obj.optString("format", "HAP")
            val w = obj.optInt("width", 848)
            val h = obj.optInt("height", 480)
            val frames = obj.optInt("frames", 0)
            item.copy(
              subtitle = "${w}x${h} $fmt · ${frames}f",
              sourceFormat = fmt,
              compileError = null,
            )
          } else {
            val err = obj?.optString("error") ?: "Clip load failed"
            Log.e(TAG, "Clip ${item.id} failed: $err")
            item.copy(compileError = err)
          }
        }
        shaderAsset != null -> {
          val src = context.assets.open(shaderAsset).bufferedReader().use { it.readText() }
          val resJson = compositor.registerIsf(item.id, src)
          val obj = runCatching { JSONObject(resJson) }.getOrNull()
          if (obj?.optBoolean("ok") == true) {
            shadersOk++
            val params = parseParams(obj)
            val passes = obj.optInt("passes", 1)
            val fmt = if (passes > 1) "ISF 2.0 (${passes}p)" else "ISF 2.0"
            item.copy(params = params, sourceFormat = fmt, compileError = null)
          } else {
            shaderErrors++
            val err = obj?.optString("error") ?: "Shader compile failed"
            Log.e(TAG, "Shader ${item.id} failed: $err")
            item.copy(compileError = err)
          }
        }
        else -> item
      }
    }

    val summary = "$clipsOk HAP clips · $shadersOk ISF shaders" +
      if (shaderErrors > 0) " ($shaderErrors err)" else " ready"
    Log.i(TAG, "Loaded bundled content: $summary")
    return updated to summary
  }

  /** Imports a user-selected .fs / .isf shader or .mov HAP clip via Android SAF. */
  fun importFromUri(uri: Uri): Result<LibraryItem> {
    return runCatching {
      val displayName = queryDisplayName(uri) ?: "imported_item"
      val lower = displayName.lowercase()
      val importDir = File(context.filesDir, "content/imported").apply { mkdirs() }
      val id = "imp_${System.currentTimeMillis()}_${displayName.replace(Regex("[^A-Za-z0-9_]"), "_").take(24)}"

      if (lower.endsWith(".mov") || lower.endsWith(".hap")) {
        val dst = File(importDir, "$id.mov")
        context.contentResolver.openInputStream(uri)?.use { input ->
          FileOutputStream(dst).use { output -> input.copyTo(output) }
        } ?: error("Cannot read clip")
        val resJson = compositor.registerClip(id, dst.absolutePath)
        val obj = JSONObject(resJson)
        if (!obj.optBoolean("ok")) error(obj.optString("error", "Not a valid HAP .mov"))
        val fmt = obj.optString("format", "HAP")
        val w = obj.optInt("width", 0)
        val h = obj.optInt("height", 0)
        val isAlpha = fmt.contains("5") || fmt.contains("A")
        LibraryItem(
          id = id,
          title = displayName.substringBeforeLast('.'),
          subtitle = "Imported · ${w}x${h} $fmt",
          section = if (isAlpha) LibrarySection.OVERLAYS else LibrarySection.BASE,
          role = if (isAlpha) LayerRole.OVERLAY else LayerRole.BASE,
          space = RenderSpace.CANVAS,
          kind = ContentKind.VIDEO,
          primaryColor = Color(0xFF00E5FF),
          secondaryColor = Color(0xFF0A1424),
          accentColor = Color(0xFFFFB300),
          powerCost = PowerCost.MEDIUM,
          reactsTo = "Imported HAP",
          defaultOpacity = if (isAlpha) 0.85f else 1f,
          defaultBlend = if (isAlpha) BlendModeOption.ADD else BlendModeOption.NORMAL,
          engineKind = "clip",
          sourceFormat = fmt,
        )
      } else {
        // Treat as ISF shader/effect (.fs, .isf, .txt, .glsl)
        val src = context.contentResolver.openInputStream(uri)?.bufferedReader()?.use { it.readText() }
          ?: error("Cannot read shader file")
        val dst = File(importDir, "$id.fs")
        dst.writeText(src)
        val resJson = compositor.registerIsf(id, src)
        val obj = JSONObject(resJson)
        if (!obj.optBoolean("ok")) error("ISF compile failed: ${obj.optString("error")}")
        val hasInput = obj.optBoolean("hasInputImage", false)
        val params = parseParams(obj)
        LibraryItem(
          id = id,
          title = displayName.substringBeforeLast('.'),
          subtitle = "Imported · ${obj.optString("description", "ISF 2.0").take(36)}",
          section = if (hasInput) LibrarySection.EFFECTS else LibrarySection.MUSIC_SHADERS,
          role = if (hasInput) LayerRole.EFFECT else LayerRole.BASE,
          space = RenderSpace.CANVAS,
          kind = if (hasInput) ContentKind.EFFECT else ContentKind.SHADER,
          primaryColor = if (hasInput) Color(0xFFFFB300) else Color(0xFF00E676),
          secondaryColor = Color(0xFF0A1018),
          accentColor = Color(0xFFFF2D78),
          powerCost = PowerCost.LOW,
          reactsTo = if (hasInput) "Imported FX" else "Imported ISF",
          defaultOpacity = if (hasInput) 0.8f else 1f,
          engineKind = "isf",
          sourceFormat = "ISF 2.0",
          params = params,
        )
      }
    }
  }

  private fun extractAsset(assetPath: String): File {
    val outFile = File(context.filesDir, assetPath)
    outFile.parentFile?.mkdirs()
    if (outFile.exists() && outFile.length() > 1024L) {
      return outFile
    }
    context.assets.open(assetPath).use { input ->
      FileOutputStream(outFile).use { output -> input.copyTo(output) }
    }
    return outFile
  }

  private fun parseParams(schemaObj: JSONObject): List<IsfParamDef> {
    val arr = schemaObj.optJSONArray("params") ?: return emptyList()
    val out = ArrayList<IsfParamDef>(arr.length())
    for (i in 0 until arr.length()) {
      val p = arr.optJSONObject(i) ?: continue
      val name = p.optString("name")
      val label = p.optString("label", name)
      when (p.optString("type")) {
        "float" -> out += IsfParamDef(
          name = name,
          label = label,
          type = IsfParamType.FLOAT,
          min = p.optDouble("min", 0.0).toFloat(),
          max = p.optDouble("max", 1.0).toFloat(),
          defaultFloat = p.optDouble("default", 0.5).toFloat(),
        )
        "bool" -> out += IsfParamDef(
          name = name,
          label = label,
          type = IsfParamType.BOOL,
          defaultBool = p.optBoolean("default", false),
        )
        "long" -> {
          val labels = mutableListOf<String>()
          val values = mutableListOf<Int>()
          val la = p.optJSONArray("labels")
          val va = p.optJSONArray("values")
          if (la != null) for (j in 0 until la.length()) labels += la.optString(j)
          if (va != null) for (j in 0 until va.length()) values += va.optInt(j)
          out += IsfParamDef(
            name = name,
            label = label,
            type = IsfParamType.LONG,
            defaultLong = p.optInt("default", 0),
            labels = labels,
            values = values,
          )
        }
        "color" -> {
          val ca = p.optJSONArray("default")
          val r = ((ca?.optDouble(0, 1.0) ?: 1.0) * 255).toInt().coerceIn(0, 255)
          val g = ((ca?.optDouble(1, 1.0) ?: 1.0) * 255).toInt().coerceIn(0, 255)
          val b = ((ca?.optDouble(2, 1.0) ?: 1.0) * 255).toInt().coerceIn(0, 255)
          val a = ((ca?.optDouble(3, 1.0) ?: 1.0) * 255).toInt().coerceIn(0, 255)
          val argb = (a shl 24) or (r shl 16) or (g shl 8) or b
          out += IsfParamDef(
            name = name,
            label = label,
            type = IsfParamType.COLOR,
            defaultColorArgb = argb,
          )
        }
      }
    }
    return out
  }

  private fun queryDisplayName(uri: Uri): String? {
    return runCatching {
      context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
        if (c.moveToFirst()) c.getString(0) else null
      }
    }.getOrNull()
  }

  companion object {
    private const val TAG = "ContentRepository"
  }
}
