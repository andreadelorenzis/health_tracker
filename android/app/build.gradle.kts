plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.parcelize") // richiesto dal Samsung Health Data SDK
}

android {
    namespace = "io.github.andreadelorenzis.healthsync"
    compileSdk = 35

    defaultConfig {
        applicationId = "io.github.andreadelorenzis.healthsync"
        minSdk = 29 // Samsung Health Data SDK: Android 10+
        targetSdk = 35
        versionCode = 2
        versionName = "0.2"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // uso personale: firmiamo la release con la chiave debug per poterla installare
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    buildFeatures { compose = true }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.work:work-runtime-ktx:2.10.0")
    implementation("com.google.android.gms:play-services-wearable:18.2.0") // ponte con l'app dell'orologio
    // Samsung Health Data SDK: il file .aar si scarica da developer.samsung.com (licenza Samsung,
    // non va nel repository) e si copia in app/libs/
    implementation(files("libs/samsung-health-data-api-1.1.0.aar"))
    implementation("com.google.code.gson:gson:2.11.0") // dipendenze dell'SDK
    implementation("androidx.databinding:databinding-runtime:8.7.3")
    implementation("androidx.databinding:databinding-adapters:8.7.3")
}
