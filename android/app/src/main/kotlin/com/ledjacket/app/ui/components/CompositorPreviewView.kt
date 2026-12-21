package com.ledjacket.app.ui.components

import android.graphics.SurfaceTexture
import android.view.Surface
import android.view.TextureView
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.ledjacket.app.engine.CompositorBridge
import com.ledjacket.app.engine.CompositorStats
import com.ledjacket.app.ui.theme.LjColors

/**
 * Hardware-accelerated 16:9 OpenGL ES 3.0 compositor viewport backed by a TextureView
 * (safe inside HorizontalPager without z-order tearing).
 */
@Composable
fun CompositorPreviewView(
  compositor: CompositorBridge,
  stats: CompositorStats,
  blackout: Boolean,
  contentStatus: String,
  onToggleBlackout: () -> Unit,
  modifier: Modifier = Modifier,
) {
  val surfaceHolder = remember { arrayOfNulls<Surface>(1) }

  DisposableEffect(compositor) {
    onDispose {
      compositor.setSurface(null)
      surfaceHolder[0]?.release()
      surfaceHolder[0] = null
    }
  }

  Box(
    modifier = modifier
      .fillMaxWidth()
      .aspectRatio(16f / 9f)
      .clip(RoundedCornerShape(14.dp))
      .background(Color(0xFF04060A))
      .border(1.dp, if (blackout) LjColors.Red.copy(alpha = 0.7f) else LjColors.Cyan.copy(alpha = 0.35f), RoundedCornerShape(14.dp)),
  ) {
    AndroidView(
      modifier = Modifier.fillMaxSize(),
      factory = { context ->
        TextureView(context).apply {
          isOpaque = true
          surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(st: SurfaceTexture, width: Int, height: Int) {
              surfaceHolder[0]?.release()
              val s = Surface(st)
              surfaceHolder[0] = s
              compositor.setSurface(s)
            }

            override fun onSurfaceTextureSizeChanged(st: SurfaceTexture, width: Int, height: Int) {
              // Compositor queries EGL surface dimensions each frame automatically.
            }

            override fun onSurfaceTextureDestroyed(st: SurfaceTexture): Boolean {
              compositor.setSurface(null)
              surfaceHolder[0]?.release()
              surfaceHolder[0] = null
              return true
            }

            override fun onSurfaceTextureUpdated(st: SurfaceTexture) = Unit
          }
        }
      },
    )

    // Compact top-left HUD pill: resolution + real compositor FPS + HAP decode path
    Row(
      modifier = Modifier
        .align(Alignment.TopStart)
        .padding(7.dp)
        .background(Color(0xB8090B10), RoundedCornerShape(6.dp))
        .border(0.8.dp, LjColors.Border, RoundedCornerShape(6.dp))
        .padding(horizontal = 7.dp, vertical = 3.dp),
      verticalAlignment = Alignment.CenterVertically,
      horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
      Text(
        text = "16:9 · 848×480",
        fontSize = 9.sp,
        fontFamily = FontFamily.Monospace,
        color = LjColors.TextPrimary,
        fontWeight = FontWeight.SemiBold,
      )
      Text(
        text = "${stats.fps.toInt()}fps",
        fontSize = 9.sp,
        fontFamily = FontFamily.Monospace,
        color = LjColors.Cyan,
      )
      Text(
        text = if (stats.s3tcSupported) "S3TC" else "BCDEC",
        fontSize = 8.sp,
        fontFamily = FontFamily.Monospace,
        color = LjColors.Green,
      )
    }

    // Quick Blackout toggle top-right
    Row(
      modifier = Modifier
        .align(Alignment.TopEnd)
        .padding(7.dp)
        .clip(RoundedCornerShape(6.dp))
        .background(if (blackout) LjColors.Red else Color(0xB8090B10))
        .border(0.8.dp, if (blackout) LjColors.Red else LjColors.Red.copy(alpha = 0.5f), RoundedCornerShape(6.dp))
        .clickable(onClick = onToggleBlackout)
        .padding(horizontal = 7.dp, vertical = 3.dp),
      verticalAlignment = Alignment.CenterVertically,
    ) {
      Icon(
        imageVector = Icons.Rounded.PowerSettingsNew,
        contentDescription = "Blackout",
        tint = if (blackout) Color.White else LjColors.Red,
        modifier = Modifier.size(11.dp),
      )
      Spacer(Modifier.width(3.dp))
      Text(
        text = if (blackout) "DARK" else "OUT",
        fontSize = 8.sp,
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.Bold,
        color = if (blackout) Color.White else LjColors.Red,
      )
    }

    // Subtle bottom-left content status pill
    if (contentStatus.isNotBlank()) {
      Text(
        text = contentStatus,
        fontSize = 8.sp,
        fontFamily = FontFamily.Monospace,
        color = LjColors.TextSecondary,
        modifier = Modifier
          .align(Alignment.BottomStart)
          .padding(7.dp)
          .background(Color(0xA6090B10), RoundedCornerShape(5.dp))
          .padding(horizontal = 6.dp, vertical = 2.dp),
      )
    }

    if (blackout) {
      Text(
        text = "BLACKOUT",
        fontSize = 11.sp,
        fontFamily = FontFamily.Monospace,
        fontWeight = FontWeight.Bold,
        color = LjColors.Red,
        modifier = Modifier
          .align(Alignment.Center)
          .background(Color(0xCC090B10), RoundedCornerShape(6.dp))
          .border(1.dp, LjColors.Red.copy(alpha = 0.7f), RoundedCornerShape(6.dp))
          .padding(horizontal = 10.dp, vertical = 4.dp),
      )
    }
  }
}
