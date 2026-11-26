# ---------------------------------------------------------------------------
# Fall-JEPA Mobile — R8 rules
#
# R8 renames classes and strips what it thinks is unused. That breaks every library here
# that resolves members by name at runtime: Gson maps JSON keys to fields via reflection,
# Retrofit turns interface methods into HTTP calls via annotations, and WebRTC calls back
# into Java from native code. Each block below is the minimum needed to keep those working;
# none of it is cargo cult — remove a block and the corresponding feature fails at runtime,
# usually silently.
# ---------------------------------------------------------------------------

# ---- Gson / DTOs ----------------------------------------------------------
# @SerializedName keeps the JSON key, but the *field* still has to exist under its name for
# Gson to write into it. Keep the DTO classes and their members.
-keep class com.falljepa.mobile.network.** { *; }
-keep class com.falljepa.mobile.data.** { *; }

# Generic signatures and annotations are read reflectively by Gson/Retrofit.
-keepattributes Signature
-keepattributes *Annotation*
-keepattributes InnerClasses
-keepattributes EnclosingMethod
-keepattributes RuntimeVisibleAnnotations
-keepattributes RuntimeVisibleParameterAnnotations

# Gson's own TypeToken trick relies on the anonymous subclass's generic superclass.
-keep class com.google.gson.reflect.TypeToken { *; }
-keep class * extends com.google.gson.reflect.TypeToken

# ---- Retrofit -------------------------------------------------------------
# Retrofit builds implementations from the interface annotations at runtime.
-keep,allowobfuscation,allowshrinking interface retrofit2.Call
-keep,allowobfuscation,allowshrinking class retrofit2.Response
-keep,allowobfuscation,allowshrinking class kotlin.coroutines.Continuation

-keepclasseswithmembers class * {
    @retrofit2.http.* <methods>;
}
-dontwarn retrofit2.**
-dontwarn okhttp3.**
-dontwarn okio.**

# ---- WebRTC ---------------------------------------------------------------
# libwebrtc calls into these from C++; renaming them crashes the call at the JNI boundary.
-keep class org.webrtc.** { *; }
-dontwarn org.webrtc.**

# ---- Media3 / ExoPlayer ---------------------------------------------------
# Media3 resolves renderers and extractors by class name from its own metadata.
-keep class androidx.media3.** { *; }
-dontwarn androidx.media3.**

# ---- Coroutines -----------------------------------------------------------
-keepclassmembers class kotlinx.coroutines.** {
    volatile <fields>;
}
-dontwarn kotlinx.coroutines.**

# ---- AndroidX / Compose ---------------------------------------------------
# Compose is already handled by its consumer rules; these silence the common reflection
# warnings that otherwise turn into build noise.
-dontwarn androidx.compose.**
-dontwarn androidx.lifecycle.**

# ---- App entry points -----------------------------------------------------
# The Activity is named in the manifest and instantiated by the framework.
-keep class com.falljepa.mobile.MainActivity { *; }
-keep class com.falljepa.mobile.push.** { *; }

# Keep line numbers so a crash report from a release build is still diagnosable, while
# hiding the original file names.
-keepattributes SourceFile,LineNumberTable
-renamesourcefileattribute SourceFile
