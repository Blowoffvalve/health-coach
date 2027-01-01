import java.time.Duration
import java.time.Instant

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "coach.app"
    compileSdk { version = release(37) { minorApiLevel = 1 } }
    defaultConfig {
        applicationId = "coach.app"
        minSdk = 34
        targetSdk = 37
        // Rises by itself: minutes since 2026 began. Every build is newer than the last, from any branch, so Android
        // never refuses one as a downgrade and a phone with a debug build still takes the next published one.
        versionCode = Duration.between(Instant.parse("2026-01-01T00:00:00Z"), Instant.now()).toMinutes().toInt()
        versionName = "0.5"
    }
    // The key Google Play knows uploads by (android/make-upload-key.sh). Kept outside the checkout.
    val uploadKey = File(System.getProperty("user.home"), ".config/coach/play-upload.jks")
    val uploadPassword = File(uploadKey.parentFile, "play-upload.password")
    if (uploadKey.exists()) signingConfigs.create("upload") {
        storeFile = uploadKey
        storePassword = uploadPassword.readText().trim()
        keyAlias = "upload"
        keyPassword = storePassword
    }
    // Coach's own key (android/make-signing-key.sh), kept outside the checkout. Without it, as in CI, Android's debug key: a phone that has
    // the app refuses such a build.
    val keys = File(System.getProperty("user.home"), ".config/coach")
    val coachKey = File(keys, "app-signing.jks").takeIf { it.exists() }?.let { file ->
        signingConfigs.create("coach") {
            storeFile = file
            storePassword = File(keys, "app-signing.password").readText().trim()
            keyAlias = "coach"
            keyPassword = storePassword
        }
    } ?: signingConfigs.getByName("debug")
    buildTypes {
        // Put on a phone over USB, so with the key of the app it has.
        debug { signingConfig = coachKey }
        release {
            // Google Play gets it as a bundle and signs what phones get with Coach's own key. Anyone may get hold of it, so nothing from this
            // computer's settings goes in (android/find-addresses.py).
            signingConfig = signingConfigs.findByName("upload") ?: coachKey
            // Two warnings in the Play Console at each upload can be ignored (#306):
            // - No deobfuscation file. R8 is off, so names aren't shortened and crashes in our own code are readable as they are. R8 would
            //   more than halve the download, but it can remove code that is only needed at run time. The unit tests and checks on
            //   emulators use debug builds, which wouldn't show that, and a medicine alarm that fails is worse than a bigger app. To turn
            //   it on, first check every screen and the medicine alarm on a release build.
            // - No debug symbols. The only native code is AndroidX's libandroidx.graphics.path.so, which comes with Compose. Google
            //   publishes it without symbols, so ndk.debugSymbolLevel adds nothing. Native code that does have them needs that setting.
        }
    }
    // Made-up health data for the emulators of verify-coach-app (src/demo). Asked for by name, so no build for a phone has it.
    if (project.hasProperty("demoHealth")) sourceSets.getByName("debug") {
        manifest.srcFile("src/demo/AndroidManifest.xml")
        java.directories += "src/demo/java"
        kotlin.directories += "src/demo/java"
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2026.12.00"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.11.1")
    // connect-testing alpha04 pins this exact client version.
    implementation("androidx.health.connect:connect-client:1.2.0-alpha05")
    implementation("androidx.work:work-runtime-ktx:2.12.0")
    // Draws the QR code for moving to a new phone, on the phone.
    implementation("com.google.zxing:core:3.6.0")
    testImplementation("junit:junit:4.13.2")
    // Android's org.json is a stub in JVM unit tests; the real one parses stream messages there.
    testImplementation("org.json:json:20250517")
    testImplementation("androidx.health.connect:connect-testing:1.0.0-alpha04")
    testImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-test:1.11.0")
}
