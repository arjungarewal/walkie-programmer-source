// Top-level build file: plugin versions come from gradle/libs.versions.toml.
// Build outputs live outside the OneDrive-synced tree (see app/build.gradle.kts for why).
layout.buildDirectory.set(file("${System.getProperty("user.home")}/.walkie-programmer-build/root"))

plugins {
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.kotlin.android) apply false
    alias(libs.plugins.kotlin.compose) apply false
    alias(libs.plugins.kotlin.serialization) apply false
    alias(libs.plugins.chaquopy) apply false
}
