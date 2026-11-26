package com.falljepa.mobile.push

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.RingtoneManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import com.falljepa.mobile.MainActivity
import com.falljepa.mobile.R
import com.falljepa.mobile.data.Alarm
import com.falljepa.mobile.data.RiskLevel

/** Posts Android notifications from socket events and background push. */
object AlarmNotifier {

    private const val CHANNEL_CRITICAL = "alarm_critical"
    private const val CHANNEL_WARNING = "alarm_warning"

    /** Creates both channels. Safe to call repeatedly; Android no-ops on existing ones. */
    fun ensureChannels(context: Context) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val mgr = context.getSystemService(NotificationManager::class.java) ?: return

        val soundUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION)
        val audioAttrs = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ALARM)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build()

        // Critical: alarm-stream audio, vibration, and it breaks through Do Not Disturb
        // because a detected fall is exactly the case DND exists to make exceptions for.
        mgr.createNotificationChannel(
            NotificationChannel(CHANNEL_CRITICAL, "跌倒告警（紧急）", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "检测到跌倒时立即提醒"
                enableVibration(true)
                vibrationPattern = longArrayOf(0, 400, 200, 400, 200, 600)
                setSound(soundUri, audioAttrs)
                enableLights(true)
                lockscreenVisibility = NotificationCompat.VISIBILITY_PRIVATE
                setBypassDnd(true)
            }
        )

        mgr.createNotificationChannel(
            NotificationChannel(CHANNEL_WARNING, "风险提醒", NotificationManager.IMPORTANCE_DEFAULT).apply {
                description = "风险等级升高时提醒"
                enableVibration(true)
                lockscreenVisibility = NotificationCompat.VISIBILITY_PRIVATE
            }
        )
    }

    /**
     * Post an alarm notification. Returns false when the user has not granted
     * POST_NOTIFICATIONS (API 33+), so the caller can surface that instead of silently
     * dropping the most important event in the product.
     */
    fun showAlarm(
        context: Context,
        alarm: Alarm,
        residentName: String?,
        room: String?,
    ): Boolean {
        val title = buildString {
            append(room ?: residentName ?: "监控设备")
            append(" · 疑似跌倒告警")
        }
        val body = buildString {
            append("风险 ").append((alarm.risk * 100).toInt()).append("%")
            residentName?.let { append(" · ").append(it) }
            append(" · 点击查看现场")
        }
        return post(context, alarm.alarmId, alarm.createdAt, alarm.riskLevel == RiskLevel.CRITICAL, title, body)
    }

    /** Cloud sends only identifiers for high-risk alarms. The detail screen fetches the record. */
    fun showCloudAlarm(context: Context, alarmId: String) = post(
        context, alarmId, System.currentTimeMillis(), critical = true,
        title = "跌倒告警", body = "点击查看告警详情",
    )

    private fun post(context: Context, alarmId: String, time: Long, critical: Boolean, title: String, body: String): Boolean {
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled() || (Build.VERSION.SDK_INT >= 33 &&
                ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
        ) return false
        ensureChannels(context)
        val channel = if (critical) CHANNEL_CRITICAL else CHANNEL_WARNING

        // Tapping opens the alarm itself, not just the app.
        val intent = Intent(context, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)
            data = android.net.Uri.Builder().scheme("falljepa").authority("alarm").appendPath(alarmId).build()
            putExtra(MainActivity.EXTRA_ALARM_ID, alarmId)
        }
        val flags = PendingIntent.FLAG_UPDATE_CURRENT or
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.M) PendingIntent.FLAG_IMMUTABLE else 0
        val pending = PendingIntent.getActivity(context, 0, intent, flags)

        val builder = NotificationCompat.Builder(context, channel)
            .setSmallIcon(R.drawable.ic_stat_alarm)
            .setContentTitle(title)
            .setContentText(body)
            .setStyle(NotificationCompat.BigTextStyle().bigText(body))
            .setPriority(
                if (critical) NotificationCompat.PRIORITY_MAX else NotificationCompat.PRIORITY_DEFAULT
            )
            .setCategory(NotificationCompat.CATEGORY_ALARM)
            .setVisibility(NotificationCompat.VISIBILITY_PRIVATE)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .setWhen(time)
            .setShowWhen(true)
            .setColor(if (critical) 0xFFE05D4F.toInt() else 0xFFE8A33D.toInt())

        val fullScreenAllowed = Build.VERSION.SDK_INT < 34 ||
            context.getSystemService(NotificationManager::class.java)?.canUseFullScreenIntent() == true
        if (critical && fullScreenAllowed) {
            val full = Intent(intent).apply {
                putExtra(MainActivity.EXTRA_FULLSCREEN_ALARM, true)
            }
            builder.setFullScreenIntent(
                PendingIntent.getActivity(context, 1, full, flags),
                true,
            )
        }

        return try {
            manager.notify(alarmId, 0, builder.build())
            true
        } catch (_: SecurityException) {
            false
        }
    }

    fun cancel(context: Context, alarmId: String) {
        NotificationManagerCompat.from(context).cancel(alarmId, 0)
    }
}
