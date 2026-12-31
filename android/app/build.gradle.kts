plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "cz.marek.klient"
    compileSdk = 36

    defaultConfig {
        minSdk = 26
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        targetSdk = 36
        versionCode = 2
        versionName = "1.0.1"
    }

    // Dvě samostatné aplikace z jednoho kódu, stejně jako OneDrive Klient a pCloud Klient pro počítač.
    flavorDimensions += "cloud"
    productFlavors {
        create("onedrive") {
            dimension = "cloud"
            applicationId = "cz.marek.onedriveklient"
            buildConfigField("String", "CLOUD", "\"od\"")
            manifestPlaceholders["schema"] = "onedriveklient"
        }
        create("pcloud") {
            dimension = "cloud"
            applicationId = "cz.marek.pcloudklient"
            buildConfigField("String", "CLOUD", "\"pc\"")
            manifestPlaceholders["schema"] = "pcloudklient"
        }
    }

    // Vlastní klíč z tajných proměnných GitHubu, jinak ladicí klíč stroje, který sestavuje (viz README).
    val ks = System.getenv("KEYSTORE_FILE").orEmpty()
    signingConfigs {
        if (ks.isNotEmpty()) create("vlastni") {
            storeFile = file(ks)
            storePassword = System.getenv("KEYSTORE_PASSWORD")
            keyAlias = System.getenv("KEY_ALIAS")
            keyPassword = System.getenv("KEYSTORE_PASSWORD")
        }
    }
    buildTypes {
        // Zkušební sestavení umí pracovat s náhradním cloudem; vydání nikdy. Bez ladicího režimu je v emulátoru několikrát rychlejší.
        debug {
            isDebuggable = findProperty("ladit") != null
            buildConfigField("boolean", "ZKOUSKA", "true")
        }
        release {
            buildConfigField("boolean", "ZKOUSKA", "false")
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName(if (ks.isNotEmpty()) "vlastni" else "debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
        freeCompilerArgs += listOf(
            "-opt-in=androidx.compose.material3.ExperimentalMaterial3Api",
            "-opt-in=androidx.compose.foundation.ExperimentalFoundationApi",
            "-opt-in=androidx.compose.foundation.layout.ExperimentalLayoutApi",
        )
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    // stejné testy klientů na počítači (Robolectric) i v emulátoru
    for (t in listOf("test", "androidTest")) sourceSets.getByName(t).java.srcDir("src/sdilene/java")
    testOptions { unitTests { isIncludeAndroidResources = true } }
    packaging { resources { excludes += setOf("/META-INF/{AL2.0,LGPL2.1}", "META-INF/DEPENDENCIES") } }
    lint {
        abortOnError = false
        checkReleaseBuilds = false
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2024.10.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation("androidx.work:work-runtime-ktx:2.10.5")

    implementation("io.coil-kt:coil-compose:2.7.0")          // náhledy
    implementation("io.coil-kt:coil-video:2.7.0")            // náhledy videí v telefonu
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("androidx.media3:media3-exoplayer:1.4.1") // přehrávání videí a hudby
    implementation("androidx.media3:media3-ui:1.4.1")
    implementation("androidx.media3:media3-datasource-okhttp:1.4.1")
    implementation("com.google.android.gms:play-services-mlkit-document-scanner:16.0.0") // skener dokumentů

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.14.1")
    testImplementation("androidx.test:core:1.6.1")
    testImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:core:1.6.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}
