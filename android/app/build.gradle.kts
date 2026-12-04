import org.jetbrains.kotlin.gradle.dsl.JvmTarget
import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
    alias(libs.plugins.chaquopy)
}

// The repository lives in OneDrive, which holds locks on files it is syncing and makes Gradle's delete/recreate
// cycles fail ("Unable to delete directory ... findCommand/debug"). Build outputs therefore go outside OneDrive.
layout.buildDirectory.set(file("${System.getProperty("user.home")}/.walkie-programmer-build/app"))

// The Python core is the Windows app's package, used in place. Chaquopy source roots must contain the
// package directory itself, and the repository root also holds tests/, packaging/ and submission/, so a
// Sync task stages just walkie_programmer/ (minus the Tk UI and CLI) into the build directory.
val pythonCoreStage = layout.buildDirectory.dir("python-core")
val stagePythonCore by tasks.registering(Sync::class) {
    from(rootProject.file("../walkie_programmer")) {
        into("walkie_programmer")
        exclude("ui/**", "cli.py", "__main__.py", "**/__pycache__/**", "**/*.pyc")
    }
    into(pythonCoreStage)
}
tasks.matching { it.name != "stagePythonCore" }.configureEach {
    // Chaquopy's tasks are added after evaluation; every task that touches Python sources depends on the stage.
    if (name.contains("Python") || name == "preBuild") dependsOn(stagePythonCore)
}

android {
    namespace = "com.walkieprogrammer"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.walkieprogrammer"
        minSdk = 24          // Chaquopy's floor; Android 7.0 and every later version
        targetSdk = 35
        versionCode = 18
        versionName = "0.5.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        ndk {
            // Python 3.13 is 64-bit only on Chaquopy. x86_64 is for the emulator.
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    // Release signing: android/keystore/walkie-release.jks (git-ignored; keep a copy, an app signed with another
    // key cannot update an installed one). The passwords are read from local.properties (`walkie.storePassword`,
    // `walkie.keyPassword`), which is never committed; without them a release build is left unsigned.
    val keystoreFile = rootProject.file("keystore/walkie-release.jks")
    val localProps = Properties().apply {
        val f = rootProject.file("local.properties"); if (f.exists()) f.inputStream().use { load(it) }
    }
    val signingStorePassword: String? = localProps.getProperty("walkie.storePassword")
    val signingKeyPassword: String? = localProps.getProperty("walkie.keyPassword")
    val canSign = keystoreFile.exists() && signingStorePassword != null && signingKeyPassword != null
    signingConfigs {
        if (canSign) {
            create("release") {
                storeFile = keystoreFile
                storePassword = signingStorePassword
                keyAlias = "walkie"
                keyPassword = signingKeyPassword
            }
        }
    }
    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            if (canSign) signingConfig = signingConfigs.getByName("release")
        }
    }
    buildFeatures {
        compose = true
        buildConfig = true   // BuildConfig.DEBUG gates the demo recorded-radio port entry
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    packaging {
        jniLibs { useLegacyPackaging = false }
    }
}

kotlin {
    compilerOptions { jvmTarget.set(JvmTarget.JVM_17) }
}

chaquopy {
    defaultConfig {
        version = "3.13"                 // same major.minor as the Windows build; buildPython is found on PATH (py -3.13)
        extractPackages("chirp")         // chirp_bridge globs chirp/drivers/*.py and CHIRP's platform module reads __file__
    }
    sourceSets {
        getByName("main") {
            srcDir(pythonCoreStage.get().asFile.path)   // walkie_programmer/
            srcDir("../../lib/chirp-android")            // chirp/ (pruned snapshot, see packaging/prune_chirp.py)
            // src/main/python holds the pyserial stub package `serial`
        }
    }
}

dependencies {
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.androidx.documentfile)
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.ui.tooling.preview)
    implementation(libs.compose.material3)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.usb.serial)
    debugImplementation(libs.compose.ui.tooling)
    debugImplementation(libs.compose.ui.test.manifest)

    testImplementation(libs.junit)
    testImplementation(libs.truth)
    testImplementation(libs.kotlinx.coroutines.test)
    androidTestImplementation(libs.androidx.test.ext.junit)
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.androidx.test.rules)
    androidTestImplementation(libs.truth)
    androidTestImplementation(libs.androidx.test.uiautomator)   // Compose's test input injection breaks on API 36
    androidTestImplementation(platform(libs.compose.bom))
    androidTestImplementation(libs.compose.ui.test.junit4)
}
