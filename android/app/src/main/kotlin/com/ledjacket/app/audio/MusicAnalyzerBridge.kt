package com.ledjacket.app.audio

import android.content.Context
import android.util.Log
import com.ledjacket.app.model.MusicSnapshot
import java.io.File
import java.io.FileOutputStream

/**
 * Kotlin JNI host for the shared C++20 lj::music::Analyzer library.
 * Keeps pre-allocated primitive buffers to avoid GC pressure during polling.
 */
class MusicAnalyzerBridge(
  private val context: Context,
  val sampleRate: Double = 48000.0,
) : AutoCloseable {

  @Volatile private var handle: Long = 0L
  @Volatile var modelLoaded: Boolean = false
    private set
  @Volatile var modelStatusMessage: String = "DSP only"
    private set

  private val scalars = FloatArray(SCALAR_COUNT)
  private val spectrum = FloatArray(64)
  private val chroma = FloatArray(12)
  private val bands = FloatArray(7)
  private val stems = FloatArray(4)
  private val sectionProbs = FloatArray(6)
  private val future = FloatArray(15)

  init {
    System.loadLibrary("ledjacket_music_jni")
    handle = nativeCreate(sampleRate)
  }

  fun loadBundledModel(enabled: Boolean) {
    val h = handle
    if (h == 0L) return
    if (!enabled) {
      recreate(enableModel = false)
      return
    }
    try {
      val modelFile = ensureModelExtracted("music.ljnet")
      val err = nativeLoadModel(h, modelFile.absolutePath)
      if (err.isEmpty()) {
        modelLoaded = true
        modelStatusMessage = "v3.ljnet active"
        Log.i(TAG, "Loaded bundled model successfully: ${modelFile.absolutePath}")
        val beatErr = try {
          nativeLoadBeatModel(h, ensureModelExtracted("beat.ljnet").absolutePath)
        } catch (t: Throwable) {
          t.message ?: "beat model error"
        }
        if (beatErr.isEmpty()) {
          modelStatusMessage = "v3.ljnet + beat model active"
        } else {
          Log.e(TAG, "Beat model load error: $beatErr")
        }
        val tensionErr = try {
          nativeLoadTensionModel(h, ensureModelExtracted("tension.ljslow").absolutePath)
        } catch (t: Throwable) {
          t.message ?: "tension model error"
        }
        if (tensionErr.isEmpty()) {
          modelStatusMessage = modelStatusMessage.replace(" active", " + tension model active")
        } else {
          Log.e(TAG, "Tension model load error: $tensionErr")
        }
      } else {
        modelLoaded = false
        modelStatusMessage = "Load failed: $err"
        Log.e(TAG, "Model load error: $err")
      }
    } catch (t: Throwable) {
      modelLoaded = false
      modelStatusMessage = "Model error: ${t.message}"
      Log.e(TAG, "Failed extracting/loading bundled model", t)
    }
  }

  @Synchronized
  fun recreate(enableModel: Boolean) {
    val old = handle
    handle = nativeCreate(sampleRate)
    modelLoaded = false
    modelStatusMessage = "DSP only"
    if (old != 0L) nativeDestroy(old)
    if (enableModel) {
      loadBundledModel(enabled = true)
    }
  }

  fun processAudio(samples: FloatArray, frames: Int, channels: Int): Boolean {
    val h = handle
    if (h == 0L) return false
    return nativeProcessAudio(h, samples, frames, channels)
  }

  @Synchronized
  fun readSnapshot(): MusicSnapshot {
    val h = handle
    if (h == 0L) return MusicSnapshot()
    nativeReadState(h, scalars, spectrum, chroma, bands, stems, sectionProbs, future)

    return MusicSnapshot(
      hopIndex = scalars[0].toLong(),
      timeSeconds = scalars[1].toDouble(),
      hopSeconds = scalars[2],
      signalPresent = scalars[3] > 0.5f,
      rms = scalars[4],
      peak = scalars[5],
      loudnessLufs = scalars[6],
      loudnessNorm = scalars[7],
      stereoWidth = scalars[8],
      centroidHz = scalars[9],
      rolloffHz = scalars[10],
      flatness = scalars[11],
      brightness = scalars[12],
      onsetStrength = scalars[13],
      onsetEnvelope = scalars[14],
      kickEnvelope = scalars[15],
      kickFired = scalars[16] > 0.5f,
      snareEnvelope = scalars[17],
      snareFired = scalars[18] > 0.5f,
      hatEnvelope = scalars[19],
      hatFired = scalars[20] > 0.5f,
      onsetRate = scalars[21],
      bpm = scalars[22],
      tempoConfidence = scalars[23],
      beatConfidence = scalars[24],
      beatPhase = scalars[25],
      barPhase = scalars[26],
      phrasePhase = scalars[27],
      beatPulse = scalars[28],
      beatInBar = scalars[29].toInt().coerceIn(0, 3),
      barInPhrase = scalars[30].toInt().coerceIn(0, 7),
      beatCount = scalars[31].toLong(),
      barCount = scalars[32].toLong(),
      beatFired = scalars[33] > 0.5f,
      downbeatFired = scalars[34] > 0.5f,
      keyRoot = scalars[35].toInt(),
      keyMinor = scalars[36] > 0.5f,
      keyConfidence = scalars[37],
      energy = scalars[38].coerceIn(0f, 1f),
      tension = scalars[39].coerceIn(0f, 1f),
      release = scalars[40].coerceIn(0f, 1f),
      releaseFired = scalars[41] > 0.5f,
      novelty = scalars[42].coerceIn(0f, 1f),
      cueRiser = scalars[43].coerceIn(0f, 1f),
      cueCrescendo = scalars[44].coerceIn(0f, 1f),
      cueBassDrop = scalars[45].coerceIn(0f, 1f),
      cueDensity = scalars[46].coerceIn(0f, 1f),
      neuralActive = scalars[47] > 0.5f,
      sectionIndex = scalars[48].toInt().coerceIn(0, 5),
      dropProb = scalars[49].coerceIn(0f, 1f),
      timeToDrop = scalars[50],
      hype = scalars[51].coerceIn(0f, 1.5f),
      anticipationActive = scalars[52] > 0.5f,
      beatsToDrop = scalars[53],
      dropConfidence = scalars[54].coerceIn(0f, 1f),
      beatsToRelease = scalars[55],
      releaseConfidence = scalars[56].coerceIn(0f, 1f),
      rise = scalars[57].coerceIn(0f, 1f),
      spectrum = spectrum.toList(),
      chroma = chroma.toList(),
      bands = bands.toList(),
      stemLevels = stems.toList(),
      sectionProbs = sectionProbs.toList(),
      futureMix = listOf(future[10], future[11], future[12], future[13], future[14]),
    )
  }

  fun reset() {
    val h = handle
    if (h != 0L) nativeReset(h)
  }

  fun nudgeTempo(factor: Double) {
    val h = handle
    if (h != 0L) nativeNudgeTempo(h, factor)
  }

  fun hopCount(): Long {
    val h = handle
    return if (h != 0L) nativeGetHopCount(h) else 0L
  }

  /** Raw native handle for direct zero-JNI-overhead wiring to the GLES3 compositor. */
  fun rawHandle(): Long = handle

  private fun ensureModelExtracted(name: String): File {
    val dir = File(context.filesDir, "models")
    if (!dir.exists()) dir.mkdirs()
    val out = File(dir, name)
    // Re-extract after every app install/update: a retrained model can keep the same byte size.
    val installed = context.packageManager.getPackageInfo(context.packageName, 0).lastUpdateTime
    val assetStream = context.assets.open("models/$name")
    assetStream.use { input ->
      val expectedBytes = input.available()
      if (out.exists() && out.length() > 100_000L && out.length() == expectedBytes.toLong() &&
          out.lastModified() >= installed) {
        return out
      }
      FileOutputStream(out).use { fos ->
        input.copyTo(fos)
      }
    }
    return out
  }

  @Synchronized
  override fun close() {
    val h = handle
    handle = 0L
    if (h != 0L) nativeDestroy(h)
  }

  private external fun nativeCreate(sampleRate: Double): Long
  private external fun nativeDestroy(handle: Long)
  private external fun nativeLoadModel(handle: Long, path: String): String
  private external fun nativeLoadBeatModel(handle: Long, path: String): String
  private external fun nativeLoadTensionModel(handle: Long, path: String): String
  private external fun nativeProcessAudio(handle: Long, samples: FloatArray, frames: Int, channels: Int): Boolean
  private external fun nativeReadState(
    handle: Long,
    scalarsOut: FloatArray,
    spectrumOut: FloatArray,
    chromaOut: FloatArray,
    bandsOut: FloatArray,
    stemsOut: FloatArray,
    sectionProbsOut: FloatArray,
    futureOut: FloatArray,
  )
  private external fun nativeReset(handle: Long)
  private external fun nativeNudgeTempo(handle: Long, factor: Double)
  private external fun nativeGetHopCount(handle: Long): Long

  companion object {
    private const val TAG = "MusicAnalyzerBridge"
    private const val SCALAR_COUNT = 58
  }
}
