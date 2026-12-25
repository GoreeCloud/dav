// SPDX-License-Identifier: GPL-3.0-only
plugins {
    alias(libs.plugins.android.library)
}

android {
    namespace = "com.goreecloud.dav.connect.engine"
    compileSdk { version = release(37) { minorApiLevel = 2 } }
    compileOptions { isCoreLibraryDesugaringEnabled = true }

    defaultConfig {
        minSdk = 26
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    // The reused part of DAVx5, from imports/davx5/prepare.sh.
    sourceSets {
        getByName("main") { kotlin.directories += "../davx5/src/main/kotlin" }
        getByName("test") { kotlin.directories += listOf("../davx5/src/test/kotlin", "src/sharedTest/kotlin") }
        getByName("androidTest") { kotlin.directories += "src/sharedTest/kotlin" }
    }

    packaging {
        resources {
            excludes += listOf("META-INF/DEPENDENCIES", "META-INF/LICENSE*", "META-INF/NOTICE*", "META-INF/*.md", "META-INF/INDEX.LIST", "LICENSE")
        }
    }

    testOptions {
        unitTests {
            isIncludeAndroidResources = true
            all { test ->
                test.maxHeapSize = "2g"
                // Robolectric needs these since Java 17.
                for (name in listOf("java.lang", "java.util", "java.io", "java.net", "java.security", "java.text", "jdk.internal.access"))
                    test.jvmArgs("--add-opens=java.base/$name=ALL-UNNAMED")
                // The answer of the server is not something that Gradle can compare.
                test.outputs.upToDateWhen { false }
            }
        }
    }
}

java { toolchain { languageVersion = JavaLanguageVersion.of(21) } }

dependencies {
    coreLibraryDesugaring(libs.android.desugaring)

    api(project(":synctools"))
    api(libs.dav4jvm) { exclude(group = "org.ogce", module = "xpp3") }      // Android has its own
    api(libs.ktor.client.core)
    implementation(libs.ktor.client.okhttp)
    implementation(libs.androidx.core)
    implementation(libs.guava)
    implementation(libs.kotlin.stdlib)
    implementation(libs.kotlinx.coroutines)
    implementation(libs.nimbus.oidc)
    compileOnly(libs.spotbugs.annotations)

    testImplementation(libs.dav4jvm)
    testImplementation(libs.junit)
    testImplementation(libs.kotest.assertions.core)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.ktor.client.mock)
    testImplementation(libs.mockk)
    testImplementation(libs.robolectric)

    androidTestImplementation(libs.androidx.test.rules)
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.junit)
}
