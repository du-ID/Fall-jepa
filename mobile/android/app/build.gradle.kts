import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

/**
 * Release signing, read from local.properties.
 *
 * Absent values are not an error: a fresh clone has no keystore, and the release build must
 * still configure (and debug must still build) for anyone who only wants to run the app. The
 * release task itself fails loudly later if it tries to package unsigned.
 */
val fjProps = Properties().apply {
    val f = rootProject.file("local.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
val fjStoreFile: String? = fjProps.getProperty("FJ_STORE_FILE")
val fjHasSigning = fjStoreFile != null && file(fjStoreFile).exists()
val offlineDemo = providers.gradleProperty("fjOfflineDemo").orNull == "true"
val firebaseMessagingEnabled = file("google-services.json").isFile
if (firebaseMessagingEnabled) apply(plugin = "com.google.gms.google-services")

android {
    namespace = "com.falljepa.mobile"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.falljepa.mobile"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "1.0"

        // Endpoints come from local.properties so a demo on someone else's machine, or a
        // build against the real Cloud, does not need a code edit. Defaults keep a fresh
        // clone working against the Mock Cloud on the developer's own host.
        val cloudBase = fjProps.getProperty("FJ_CLOUD_BASE") ?: "http://10.0.2.2:8080"
        val edgeBase = fjProps.getProperty("FJ_EDGE_SIGNALING_BASE") ?: "http://10.0.2.2:8090"
        val rtspTemplate = fjProps.getProperty("FJ_MEDIA_URL_TEMPLATE")
            ?: "rtsp://10.0.2.2:8554/live/{device}"
        buildConfigField("String", "CLOUD_BASE", "\"$cloudBase\"")
        buildConfigField("String", "EDGE_SIGNALING_BASE", "\"$edgeBase\"")
        buildConfigField("String", "MEDIA_URL_TEMPLATE", "\"$rtspTemplate\"")
        buildConfigField("boolean", "OFFLINE_DEMO", "false")
        manifestPlaceholders["appLabel"] = "Fall-JEPA"

        // WebRTC ships a 12MB .so per ABI. 64-bit covers every device from 2017 on;
        // 32-bit builds only add weight to a demo APK.
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    signingConfigs {
        if (fjHasSigning) {
            create("release") {
                storeFile = file(fjStoreFile!!)
                storePassword = fjProps.getProperty("FJ_STORE_PASSWORD")
                keyAlias = fjProps.getProperty("FJ_KEY_ALIAS")
                keyPassword = fjProps.getProperty("FJ_KEY_PASSWORD")
                // Both schemes: v2/v3 for anything current, v1 so an old device can still
                // verify the APK during a demo.
                enableV1Signing = true
                enableV2Signing = true
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
            if (fjHasSigning) signingConfig = signingConfigs.getByName("release")
        }
        debug {
            if (offlineDemo) {
                applicationIdSuffix = ".preview"
                versionNameSuffix = "-preview"
                buildConfigField("boolean", "OFFLINE_DEMO", "true")
                manifestPlaceholders["appLabel"] = "Fall-JEPA 体验版"
            } else {
                versionNameSuffix = "-debug"
            }
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    buildFeatures {
        compose = true
        // Endpoints are injected as BuildConfig fields from local.properties.
        buildConfig = true
    }
    sourceSets.getByName("main").java.srcDir(
        if (firebaseMessagingEnabled) "src/fcm/java" else "src/noFcm/java",
    )
    if (firebaseMessagingEnabled) {
        sourceSets.getByName("debug").manifest.srcFile("src/fcm/AndroidManifest.xml")
        sourceSets.getByName("release").manifest.srcFile("src/fcm/AndroidManifest.xml")
    }
    testOptions {
        unitTests {
            // Robolectric needs the merged resources and manifest to build a real Context.
            isIncludeAndroidResources = true
        }
    }
    packaging {
        resources {
            // WebRTC and Media3 both ship these; duplicates abort the merge.
            excludes += setOf(
                "/META-INF/{AL2.0,LGPL2.1}",
                "/META-INF/DEPENDENCIES",
                "/META-INF/LICENSE*",
                "/META-INF/NOTICE*",
                "/META-INF/*.kotlin_module",
            )
        }
    }
}

dependencies {
    if (firebaseMessagingEnabled) implementation("com.google.firebase:firebase-messaging:24.0.3")
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.4")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.4")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.4")
    implementation("androidx.activity:activity-compose:1.9.1")
    implementation(platform("androidx.compose:compose-bom:2024.09.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    debugImplementation("androidx.compose.ui:ui-tooling")

    // networking — REST + WebSocket against the Cloud contract
    implementation("com.squareup.retrofit2:retrofit:2.11.0")
    implementation("com.squareup.retrofit2:converter-gson:2.11.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.squareup.okhttp3:logging-interceptor:4.12.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")

    // live video — Media3 covers RTSP (IP cameras), HLS (streaming) and MP4 (playback)
    implementation("androidx.media3:media3-exoplayer:1.4.1")
    implementation("androidx.media3:media3-exoplayer-hls:1.4.1")
    implementation("androidx.media3:media3-exoplayer-rtsp:1.4.1")
    implementation("androidx.media3:media3-ui:1.4.1")

    // WebRTC — the contract's target transport for PC/Mobile live view (Section 3.9).
    // Stream's fork is the maintained build of libwebrtc for Android.
    implementation("io.github.webrtc-sdk:android:125.6422.07")

    // JVM unit tests. The logic worth testing here (time labels, state transitions, risk
    // mapping, DTO parsing) has no Android dependency, so these run in milliseconds on the
    // JVM and need no device — which is the only way they get run.
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.8.1")
    testImplementation("com.google.truth:truth:1.4.2")
    // Robolectric gives the JVM a real Android Context, so file-backed classes like
    // SnapshotStore can be tested without a device. Without it the only untested code left
    // in the app is exactly the code that touches the filesystem — the part most likely to
    // fail on a user's phone and least likely to be caught by a screenshot.
    testImplementation("org.robolectric:robolectric:4.13")
    testImplementation("androidx.test:core:1.6.1")

    // Encrypted storage for the refresh token — a long-lived credential should not sit in
    // cleartext on a device that can be lost.
    implementation("androidx.security:security-crypto:1.1.0-alpha06")
}
