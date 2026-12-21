package com.ledjacket.app.engine

import android.view.Surface
import androidx.compose.runtime.Immutable

@Immutable
data class CompositorStats(
  val fps: Float = 0f,
  val frameTimeMs: Float = 0f,
  val s3tcSupported: Boolean = false,
  val activeLayers: Int = 0,
)

/**
 * Kotlin JNI bridge to the dedicated C++20 OpenGL ES 3.0 16:9 compositor.
 * All GL calls happen exclusively on the compositor's own render thread.
 */
class CompositorBridge : AutoCloseable {
  @Volatile private var handle: Long = 0L
  private val statsBuf = FloatArray(4)

  init {
    System.loadLibrary("ledjacket_music_jni")
    handle = nativeCreate()
  }

  fun attachAnalyzer(analyzerHandle: Long) {
    val h = handle
    if (h != 0L && analyzerHandle != 0L) {
      nativeAttachAnalyzer(h, analyzerHandle)
    }
  }

  fun setSurface(surface: Surface?) {
    val h = handle
    if (h != 0L) nativeSetSurface(h, surface)
  }

  fun registerClip(id: String, filePath: String): String {
    val h = handle
    return if (h != 0L) nativeRegisterClip(h, id, filePath) else """{"ok":false,"error":"closed"}"""
  }

  fun registerIsf(id: String, sourceCode: String): String {
    val h = handle
    return if (h != 0L) nativeRegisterIsf(h, id, sourceCode) else """{"ok":false,"error":"closed"}"""
  }

  fun setSceneJson(json: String) {
    val h = handle
    if (h != 0L) nativeSetScene(h, json)
  }

  @Synchronized
  fun readStats(): CompositorStats {
    val h = handle
    if (h == 0L) return CompositorStats()
    nativeGetStats(h, statsBuf)
    return CompositorStats(
      fps = statsBuf[0],
      frameTimeMs = statsBuf[1],
      s3tcSupported = statsBuf[2] > 0.5f,
      activeLayers = statsBuf[3].toInt(),
    )
  }

  @Synchronized
  override fun close() {
    val h = handle
    handle = 0L
    if (h != 0L) nativeDestroy(h)
  }

  private external fun nativeCreate(): Long
  private external fun nativeDestroy(handle: Long)
  private external fun nativeAttachAnalyzer(handle: Long, analyzerHandle: Long)
  private external fun nativeSetSurface(handle: Long, surface: Surface?)
  private external fun nativeRegisterClip(handle: Long, id: String, filePath: String): String
  private external fun nativeRegisterIsf(handle: Long, id: String, sourceCode: String): String
  private external fun nativeSetScene(handle: Long, sceneJson: String)
  private external fun nativeGetStats(handle: Long, statsOut: FloatArray)
}
