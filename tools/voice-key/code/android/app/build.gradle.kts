plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.aksaeri.voicekey"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.aksaeri.voicekey"
        minSdk = 33
        targetSdk = 34
        versionCode = 10
        versionName = "1.8.1"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

// Deliberately no dependencies: the server accepts a raw-body POST, so
// HttpURLConnection + org.json (both in the platform) cover everything.
// Zero libraries keeps the APK ~1 MB and the build fast.
// Runtime dependencies stay at zero by design — see the note above.
// JUnit is testImplementation only: it runs on the JVM and never enters the APK.
dependencies {
    testImplementation("junit:junit:4.13.2")
}
