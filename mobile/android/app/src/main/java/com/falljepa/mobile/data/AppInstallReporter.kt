package com.falljepa.mobile.data

import android.content.Context
import android.os.Build
import android.util.Log
import com.falljepa.mobile.BuildConfig
import com.falljepa.mobile.network.AppUpdateCheckDto
import com.falljepa.mobile.network.InstallReportRequest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import java.util.UUID

/**
 * 应用安装上报与更新检查（M13）。
 * - 登录后上报安装（POST /app-installs，需 install_key/platform/version/os/model）
 * - 启动时检查更新（GET /app-updates/check，公开接口，登录前也可用）
 * 后端 version 需符合 x.y.z，故对 BuildConfig.VERSION_NAME 做规范化。
 */
object AppInstallReporter {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val repo = FallJepaRepository()

    private fun normalizedVersion(): String {
        val digits = BuildConfig.VERSION_NAME.takeWhile { it.isDigit() || it == '.' }.trimEnd('.')
        val parts = digits.split(".").filter { it.isNotEmpty() }
        return when {
            parts.size >= 3 -> parts.take(3).joinToString(".")
            parts.size == 2 -> "$digits.0"
            parts.size == 1 -> "$digits.0.0"
            else -> "0.0.0"
        }
    }

    private fun installKey(context: Context): String {
        val prefs = context.getSharedPreferences("app_install", Context.MODE_PRIVATE)
        prefs.getString("install_key", null)?.let { return it }
        return UUID.randomUUID().toString().also { prefs.edit().putString("install_key", it).apply() }
    }

    fun report(context: Context) {
        val ctx = context.applicationContext
        scope.launch {
            val result = repo.reportAppInstall(
                InstallReportRequest(
                    installKey = installKey(ctx),
                    platform = "ANDROID",
                    channel = "STABLE",
                    appVersion = normalizedVersion(),
                    buildNumber = BuildConfig.VERSION_CODE,
                    osVersion = Build.VERSION.RELEASE,
                    deviceModel = Build.MODEL,
                ),
            )
            Log.i("AppInstall", "report result=$result")
        }
    }

    fun check(context: Context, onResult: (AppUpdateCheckDto?) -> Unit = {}) {
        val ctx = context.applicationContext
        scope.launch {
            val result = repo.checkAppUpdate(
                "ANDROID", normalizedVersion(), BuildConfig.VERSION_CODE, "STABLE", installKey(ctx),
            )
            onResult((result as? Outcome.Ok)?.value)
        }
    }
}