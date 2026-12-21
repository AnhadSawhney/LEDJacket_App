package com.ledjacket.app.audio

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioPlaybackCaptureConfiguration
import android.media.AudioRecord
import android.media.MediaRecorder
import android.media.projection.MediaProjection
import android.os.Process
import android.util.Log
import com.ledjacket.app.model.AudioSourceMode
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.PI
import kotlin.math.exp
import kotlin.math.sin
import kotlin.math.tanh
import kotlin.random.Random

/**
 * Captures audio from Demo Synth, Microphone, or MediaProjection Playback Loopback
 * and pushes interleaved float32 samples directly into the real C++ lj::music::Analyzer.
 */
class AudioCaptureManager(
  private val analyzer: MusicAnalyzerBridge,
  private val onStatusMessage: (String) -> Unit,
  private val onLoopbackRevoked: () -> Unit,
) {
  private val sampleRate = 48000
  private val running = AtomicBoolean(false)
  private var workerThread: Thread? = null
  private var activeMode: AudioSourceMode = AudioSourceMode.IDLE
  private var activeProjection: MediaProjection? = null

  @Volatile var inputLevelRms: Float = 0f
    private set

  fun start(mode: AudioSourceMode, mediaProjection: MediaProjection? = null) {
    stop()
    activeMode = mode
    activeProjection = mediaProjection
    if (mode == AudioSourceMode.IDLE) {
      inputLevelRms = 0f
      onStatusMessage("Idle (silence)")
      return
    }

    running.set(true)
    workerThread = Thread({
      Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO)
      when (mode) {
        AudioSourceMode.DEMO -> runDemoSynthLoop()
        AudioSourceMode.MIC -> runMicrophoneLoop()
        AudioSourceMode.LOOPBACK -> runLoopbackLoop(mediaProjection)
        AudioSourceMode.IDLE -> Unit
      }
    }, "lj-audio-$mode").apply {
      isDaemon = true
      start()
    }
  }

  fun stop() {
    running.set(false)
    workerThread?.join(400)
    workerThread = null
    activeProjection = null
    inputLevelRms = 0f
  }

  /**
   * Procedural 128 BPM electronic arrangement (kick/snare/hat/bass/arp/build-and-drop)
   * fed into the real C++20 lj::music::Analyzer so beats, spectrum, stems, tension,
   * and drops animate realistically with zero audio permissions required.
   */
  private fun runDemoSynthLoop() {
    onStatusMessage("Demo synth (128 BPM → lj_music)")
    val blockFrames = 480 // 10 ms hop at 48 kHz
    val buf = FloatArray(blockFrames * 2) // stereo for stereo width
    val bpm = 128.0
    val secPerBeat = 60.0 / bpm
    val chordRoots = doubleArrayOf(55.0, 55.0, 65.41, 73.42) // A1, A1, C2, D2-ish vibe
    val arpOffsets = doubleArrayOf(1.0, 1.1892, 1.4983, 1.7818, 2.0, 1.4983, 1.1892, 1.4983)
    val rng = Random(42)

    var sampleIdx = 0L
    var bassPhase = 0.0
    var leadPhase = 0.0
    var riserPhase = 0.0
    var nextWakeNs = System.nanoTime()
    val blockNs = (blockFrames * 1_000_000_000L) / sampleRate

    while (running.get()) {
      var sumSq = 0.0
      for (i in 0 until blockFrames) {
        val t = sampleIdx.toDouble() / sampleRate
        val totalBeats = t / secPerBeat
        val beatInBar = (totalBeats.toInt() % 4)
        val barInCycle = ((totalBeats / 4.0).toInt() % 16)
        val beatFrac = totalBeats - totalBeats.toInt()
        val eighthFrac = (totalBeats * 2.0) - (totalBeats * 2.0).toInt()
        val sixteenthFrac = (totalBeats * 4.0) - (totalBeats * 4.0).toInt()

        // 16-bar structure: 0..5 Groove, 6..7 Build, 8..13 Drop, 14..15 Breakdown
        val isBuild = barInCycle in 6..7
        val isDrop = barInCycle in 8..13
        val isBreak = barInCycle in 14..15
        val buildProgress = if (isBuild) ((barInCycle - 6) * 4.0 + beatInBar + beatFrac) / 8.0 else 0.0

        // Kick drum
        var kick = 0.0
        if (!isBreak && (!isBuild || (barInCycle == 6 && beatInBar % 2 == 0))) {
          val kEnv = exp(-beatFrac * 11.5)
          val kFreq = 46.0 + 135.0 * exp(-beatFrac * 24.0)
          kick = sin(2.0 * PI * kFreq * (beatFrac * secPerBeat)) * kEnv * (if (isDrop) 0.92 else 0.72)
        }

        // Snare / clap (backbeat in groove/drop, accelerating roll in build)
        var snare = 0.0
        if ((beatInBar == 1 || beatInBar == 3) && !isBreak && !isBuild) {
          val sEnv = exp(-beatFrac * 18.0)
          snare = (rng.nextDouble(-1.0, 1.0) * 0.55 + sin(2.0 * PI * 195.0 * beatFrac) * 0.35) * sEnv * 0.42
        } else if (isBuild) {
          val subFrac = if (barInCycle == 6) eighthFrac else sixteenthFrac
          val sEnv = exp(-subFrac * 15.0)
          snare = rng.nextDouble(-1.0, 1.0) * sEnv * (0.18 + 0.38 * buildProgress)
        }

        // Offbeat hi-hat
        var hat = 0.0
        if (!isBreak && eighthFrac > 0.0) {
          val isOffbeat = ((totalBeats * 2.0).toInt() % 2) == 1
          val hScale = if (isOffbeat) (if (isDrop) 0.24 else 0.16) else (if (isDrop) 0.09 else 0.04)
          hat = rng.nextDouble(-1.0, 1.0) * exp(-eighthFrac * 28.0) * hScale
        }

        // Pumping sub bass
        val rootHz = chordRoots[(barInCycle / 2) % chordRoots.size]
        val bassEnv = if (isBreak) 0.15 else if (isBuild) (1.0 - buildProgress) * 0.25 else (1.0 - exp(-beatFrac * 10.0))
        bassPhase += rootHz / sampleRate
        if (bassPhase > 1.0) bassPhase -= 1.0
        val bass = (sin(2.0 * PI * bassPhase) + 0.28 * sin(4.0 * PI * bassPhase)) *
          bassEnv * (if (isDrop) 0.45 else 0.28)

        // Stereo arp / lead
        val step = (totalBeats * 4.0).toInt() % arpOffsets.size
        val arpHz = rootHz * 4.0 * arpOffsets[step]
        leadPhase += arpHz / sampleRate
        if (leadPhase > 1.0) leadPhase -= 1.0
        val saw = (2.0 * leadPhase - 1.0) * 0.55 + sin(2.0 * PI * leadPhase) * 0.45
        val arpEnv = exp(-sixteenthFrac * (if (isBreak) 4.0 else 7.5))
        val leadGain = when {
          isDrop -> 0.22
          isBuild -> 0.18 + 0.12 * buildProgress
          isBreak -> 0.20
          else -> 0.14
        }
        val leadL = saw * arpEnv * leadGain * (0.85 + 0.15 * sin(2.0 * PI * t * 0.7))
        val leadR = saw * arpEnv * leadGain * (0.85 - 0.15 * sin(2.0 * PI * t * 0.7))

        // Build riser sweep
        var riser = 0.0
        if (isBuild) {
          val rFreq = 260.0 + buildProgress * buildProgress * 2200.0
          riserPhase += rFreq / sampleRate
          if (riserPhase > 1.0) riserPhase -= 1.0
          riser = (sin(2.0 * PI * riserPhase) * 0.2 + rng.nextDouble(-1.0, 1.0) * 0.18) * buildProgress
        }

        val l = tanh((kick + snare + hat + bass + leadL + riser) * 0.95).toFloat()
        val r = tanh((kick + snare * 0.9 + hat * 1.1 + bass + leadR + riser) * 0.95).toFloat()
        buf[i * 2] = l
        buf[i * 2 + 1] = r
        sumSq += 0.5 * (l * l + r * r)
        sampleIdx++
      }

      inputLevelRms = kotlin.math.sqrt(sumSq / blockFrames).toFloat().coerceIn(0f, 1f)
      analyzer.processAudio(buf, blockFrames, 2)

      nextWakeNs += blockNs
      val sleepNs = nextWakeNs - System.nanoTime()
      if (sleepNs > 1_000_000L) {
        try {
          Thread.sleep(sleepNs / 1_000_000L, (sleepNs % 1_000_000L).toInt())
        } catch (_: InterruptedException) {
          break
        }
      } else if (sleepNs < -50_000_000L) {
        nextWakeNs = System.nanoTime()
      }
    }
  }

  @SuppressLint("MissingPermission")
  private fun runMicrophoneLoop() {
    val minBuf = AudioRecord.getMinBufferSize(
      sampleRate,
      AudioFormat.CHANNEL_IN_MONO,
      AudioFormat.ENCODING_PCM_FLOAT,
    ).coerceAtLeast(1920 * 4)

    val record = try {
      AudioRecord.Builder()
        .setAudioSource(MediaRecorder.AudioSource.UNPROCESSED)
        .setAudioFormat(
          AudioFormat.Builder()
            .setEncoding(AudioFormat.ENCODING_PCM_FLOAT)
            .setSampleRate(sampleRate)
            .setChannelMask(AudioFormat.CHANNEL_IN_MONO)
            .build(),
        )
        .setBufferSizeInBytes(minBuf * 2)
        .build()
    } catch (_: Throwable) {
      null
    }?.takeIf { it.state == AudioRecord.STATE_INITIALIZED } ?: run {
      try {
        AudioRecord(
          MediaRecorder.AudioSource.MIC,
          sampleRate,
          AudioFormat.CHANNEL_IN_MONO,
          AudioFormat.ENCODING_PCM_FLOAT,
          minBuf * 2,
        )
      } catch (t: Throwable) {
        onStatusMessage("Mic init failed: ${t.message}")
        Log.e(TAG, "Mic AudioRecord init failed", t)
        return
      }
    }

    if (record.state != AudioRecord.STATE_INITIALIZED) {
      onStatusMessage("Microphone unavailable")
      record.release()
      return
    }

    val readBuf = FloatArray(480)
    try {
      record.startRecording()
      onStatusMessage("Microphone live (48 kHz)")
      while (running.get()) {
        val n = record.read(readBuf, 0, readBuf.size, AudioRecord.READ_BLOCKING)
        if (n > 0) {
          var sumSq = 0.0
          for (i in 0 until n) sumSq += readBuf[i] * readBuf[i]
          inputLevelRms = kotlin.math.sqrt(sumSq / n).toFloat().coerceIn(0f, 1f)
          analyzer.processAudio(readBuf, n, 1)
        } else if (n < 0) {
          Log.w(TAG, "Mic read error: $n")
          break
        }
      }
    } finally {
      runCatching { record.stop() }
      record.release()
    }
  }

  @SuppressLint("MissingPermission")
  private fun runLoopbackLoop(projection: MediaProjection?) {
    if (projection == null) {
      onStatusMessage("Loopback requires permission")
      onLoopbackRevoked()
      return
    }

    val config = AudioPlaybackCaptureConfiguration.Builder(projection)
      .addMatchingUsage(AudioAttributes.USAGE_MEDIA)
      .addMatchingUsage(AudioAttributes.USAGE_GAME)
      .addMatchingUsage(AudioAttributes.USAGE_UNKNOWN)
      .build()

    val format = AudioFormat.Builder()
      .setEncoding(AudioFormat.ENCODING_PCM_FLOAT)
      .setSampleRate(sampleRate)
      .setChannelMask(AudioFormat.CHANNEL_IN_STEREO)
      .build()

    val minBuf = AudioRecord.getMinBufferSize(
      sampleRate,
      AudioFormat.CHANNEL_IN_STEREO,
      AudioFormat.ENCODING_PCM_FLOAT,
    ).coerceAtLeast(1920 * 8)

    val record = try {
      AudioRecord.Builder()
        .setAudioFormat(format)
        .setBufferSizeInBytes(minBuf * 2)
        .setAudioPlaybackCaptureConfig(config)
        .build()
    } catch (t: Throwable) {
      Log.e(TAG, "Playback capture init failed", t)
      onStatusMessage("Loopback unavailable: ${t.message}")
      onLoopbackRevoked()
      return
    }

    if (record.state != AudioRecord.STATE_INITIALIZED) {
      record.release()
      onStatusMessage("Loopback init failed")
      onLoopbackRevoked()
      return
    }

    val callback = object : MediaProjection.Callback() {
      override fun onStop() {
        Log.i(TAG, "MediaProjection revoked by system")
        running.set(false)
        onLoopbackRevoked()
      }
    }
    projection.registerCallback(callback, null)

    val readBuf = FloatArray(480 * 2)
    try {
      record.startRecording()
      onStatusMessage("Playback loopback active")
      while (running.get()) {
        val n = record.read(readBuf, 0, readBuf.size, AudioRecord.READ_BLOCKING)
        if (n > 0) {
          var sumSq = 0.0
          for (i in 0 until n) sumSq += readBuf[i] * readBuf[i]
          inputLevelRms = kotlin.math.sqrt(sumSq / n).toFloat().coerceIn(0f, 1f)
          analyzer.processAudio(readBuf, n / 2, 2)
        } else if (n < 0) {
          break
        }
      }
    } finally {
      runCatching { projection.unregisterCallback(callback) }
      runCatching { record.stop() }
      record.release()
    }
  }

  companion object {
    private const val TAG = "AudioCaptureManager"
  }
}
