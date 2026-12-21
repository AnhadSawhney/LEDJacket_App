package com.ledjacket.app

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Color
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.core.content.ContextCompat
import com.ledjacket.app.model.AudioSourceMode
import com.ledjacket.app.state.JacketViewModel
import com.ledjacket.app.ui.MainScreen
import com.ledjacket.app.ui.theme.LEDJacketTheme

class MainActivity : ComponentActivity() {

  private val viewModel: JacketViewModel by viewModels()

  private val micPermissionLauncher = registerForActivityResult(
    ActivityResultContracts.RequestPermission(),
  ) { granted ->
    if (granted) {
      viewModel.setAudioSource(AudioSourceMode.MIC)
    } else {
      viewModel.showToast("Microphone permission denied — staying on ${viewModel.settings.value.audioSource.label}")
    }
  }

  private val importContentLauncher = registerForActivityResult(
    ActivityResultContracts.OpenDocument(),
  ) { uri ->
    if (uri != null) {
      viewModel.importContentUri(uri)
    }
  }

  private val notifPermissionLauncher = registerForActivityResult(
    ActivityResultContracts.RequestPermission(),
  ) { /* Optional notification permission */ }

  private val mediaProjectionLauncher = registerForActivityResult(
    ActivityResultContracts.StartActivityForResult(),
  ) { result ->
    val data = result.data
    if (result.resultCode == RESULT_OK && data != null) {
      val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
      val projection = runCatching { mpm.getMediaProjection(result.resultCode, data) }.getOrNull()
      if (projection != null) {
        viewModel.setAudioSource(AudioSourceMode.LOOPBACK, projection)
      } else {
        viewModel.showToast("Could not acquire playback capture session")
      }
    } else {
      viewModel.showToast("Playback capture cancelled")
    }
  }

  override fun onCreate(savedInstanceState: Bundle?) {
    super.onCreate(savedInstanceState)
    enableEdgeToEdge(
      statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
      navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
    )

    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
      ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
    ) {
      notifPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
    }

    setContent {
      LEDJacketTheme {
        MainScreen(
          viewModel = viewModel,
          onRequestAudioSource = ::requestAudioSource,
          onImportContent = { importContentLauncher.launch(arrayOf("*/*")) },
        )
      }
    }
  }

  private fun requestAudioSource(mode: AudioSourceMode) {
    when (mode) {
      AudioSourceMode.DEMO, AudioSourceMode.IDLE -> viewModel.setAudioSource(mode)
      AudioSourceMode.MIC -> {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
          viewModel.setAudioSource(AudioSourceMode.MIC)
        } else {
          micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
        }
      }
      AudioSourceMode.LOOPBACK -> {
        val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        mediaProjectionLauncher.launch(mpm.createScreenCaptureIntent())
      }
    }
  }
}
