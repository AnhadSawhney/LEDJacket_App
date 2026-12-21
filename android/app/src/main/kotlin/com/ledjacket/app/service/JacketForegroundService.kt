package com.ledjacket.app.service

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.ledjacket.app.MainActivity

/**
 * Lightweight foreground service wrapper matching docs/09_app_ui.md.
 * Carefully guards Android 14+ / API 37 foreground service types so it only
 * promotes with the type whose runtime permission / consent is actually held.
 */
class JacketForegroundService : Service() {

  override fun onBind(intent: Intent?): IBinder? = null

  override fun onCreate() {
    super.onCreate()
    createNotificationChannel()
  }

  override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
    when (intent?.action) {
      ACTION_BLACKOUT -> {
        onBlackoutCallback?.invoke()
        updateNotification(
          sourceLabel = intent.getStringExtra(EXTRA_SOURCE) ?: "Demo",
          bpm = intent.getFloatExtra(EXTRA_BPM, 0f),
          blackout = true,
        )
        return START_NOT_STICKY
      }
      ACTION_STOP -> {
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
        return START_NOT_STICKY
      }
    }

    val source = intent?.getStringExtra(EXTRA_SOURCE) ?: "Demo"
    val bpm = intent?.getFloatExtra(EXTRA_BPM, 0f) ?: 0f
    val hasProjection = intent?.getBooleanExtra(EXTRA_HAS_PROJECTION, false) ?: false
    val hasMic = ContextCompat.checkSelfPermission(
      this,
      Manifest.permission.RECORD_AUDIO,
    ) == PackageManager.PERMISSION_GRANTED

    val fgsType = when {
      hasProjection -> ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
      hasMic -> ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
      else -> {
        // Without mic or projection consent, stay idle/unpromoted rather than throwing SecurityException.
        stopSelf()
        return START_NOT_STICKY
      }
    }

    val notif = buildNotification(source, bpm, blackout = false)
    runCatching {
      if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
        startForeground(NOTIFICATION_ID, notif, fgsType)
      } else {
        startForeground(NOTIFICATION_ID, notif)
      }
    }.onFailure {
      stopSelf()
    }
    return START_NOT_STICKY
  }

  private fun updateNotification(sourceLabel: String, bpm: Float, blackout: Boolean) {
    val mgr = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    mgr.notify(NOTIFICATION_ID, buildNotification(sourceLabel, bpm, blackout))
  }

  private fun buildNotification(sourceLabel: String, bpm: Float, blackout: Boolean): Notification {
    val openIntent = PendingIntent.getActivity(
      this,
      0,
      Intent(this, MainActivity::class.java).apply {
        flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
      },
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    val blackoutIntent = PendingIntent.getService(
      this,
      1,
      Intent(this, JacketForegroundService::class.java).apply {
        action = ACTION_BLACKOUT
        putExtra(EXTRA_SOURCE, sourceLabel)
        putExtra(EXTRA_BPM, bpm)
      },
      PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
    )

    val bpmText = if (bpm > 1f) "${bpm.toInt()} BPM" else "-- BPM"
    val body = if (blackout) "BLACKOUT ACTIVE · $sourceLabel" else "$sourceLabel · $bpmText · Preview mode"

    return NotificationCompat.Builder(this, CHANNEL_ID)
      .setSmallIcon(android.R.drawable.ic_media_play)
      .setContentTitle("LEDJacket Analyzer")
      .setContentText(body)
      .setOngoing(true)
      .setOnlyAlertOnce(true)
      .setContentIntent(openIntent)
      .addAction(0, "Blackout", blackoutIntent)
      .build()
  }

  private fun createNotificationChannel() {
    val mgr = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
    if (mgr.getNotificationChannel(CHANNEL_ID) == null) {
      val channel = NotificationChannel(
        CHANNEL_ID,
        "LEDJacket Session",
        NotificationManager.IMPORTANCE_LOW,
      ).apply {
        description = "Keeps music analysis active in the background"
      }
      mgr.createNotificationChannel(channel)
    }
  }

  companion object {
    private const val CHANNEL_ID = "ledjacket_session"
    private const val NOTIFICATION_ID = 1001
    const val ACTION_BLACKOUT = "com.ledjacket.app.action.BLACKOUT"
    const val ACTION_STOP = "com.ledjacket.app.action.STOP"
    const val EXTRA_SOURCE = "extra_source"
    const val EXTRA_BPM = "extra_bpm"
    const val EXTRA_HAS_PROJECTION = "extra_has_projection"

    @Volatile var onBlackoutCallback: (() -> Unit)? = null

    fun startOrUpdate(
      context: Context,
      source: String,
      bpm: Float,
      hasProjection: Boolean = false,
    ) {
      val hasMic = ContextCompat.checkSelfPermission(
        context,
        Manifest.permission.RECORD_AUDIO,
      ) == PackageManager.PERMISSION_GRANTED
      if (!hasMic && !hasProjection) return

      val intent = Intent(context, JacketForegroundService::class.java).apply {
        putExtra(EXTRA_SOURCE, source)
        putExtra(EXTRA_BPM, bpm)
        putExtra(EXTRA_HAS_PROJECTION, hasProjection)
      }
      runCatching { ContextCompat.startForegroundService(context, intent) }
    }

    fun stop(context: Context) {
      context.stopService(Intent(context, JacketForegroundService::class.java))
    }
  }
}
