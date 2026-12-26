// SPDX-License-Identifier: GPL-3.0-only
plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.compose.compiler)
}

android {
    namespace = "com.goreecloud.dav.connect"
    compileSdk { version = release(37) { minorApiLevel = 2 } }

    defaultConfig {
        applicationId = "com.goreecloud.dav.connect"
        minSdk = 26
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0-dev"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    buildTypes {
        // A development build can sit beside a future signed one. Kinds of accounts need one owner, so it has its own.
        debug {
            applicationIdSuffix = ".dev"
            resValue("string", "connect_account_type", "com.goreecloud.dav.connect.dev")
            resValue("string", "connect_book_type", "com.goreecloud.dav.connect.dev.book")
        }
        // For trying the app on one phone with a test server in a private network. It has the real name, because
        // GoreeCloud Identity answers only to that. The folder holds the test server's certificate; it is never in here.
        providers.gradleProperty("dav.trial").orNull?.let { folder ->
            create("trial") {
                initWith(getByName("release"))
                matchingFallbacks += "release"
                signingConfig = signingConfigs.getByName("debug")
                versionNameSuffix = "-trial"
                sourceSets.getByName("trial").res.srcDir(folder)
            }
        }
    }
    compileOptions { isCoreLibraryDesugaringEnabled = true }
    buildFeatures {
        compose = true
        buildConfig = true
        resValues = true
    }
    packaging {
        resources { excludes += listOf("META-INF/DEPENDENCIES", "META-INF/LICENSE*", "META-INF/NOTICE*", "META-INF/*.md", "META-INF/INDEX.LIST", "LICENSE") }
    }
    testOptions { unitTests { isIncludeAndroidResources = true } }
}

java { toolchain { languageVersion = JavaLanguageVersion.of(21) } }

dependencies {
    coreLibraryDesugaring(libs.android.desugaring)

    implementation(project(":engine"))
    implementation(project(":gc-ui-compose"))
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.browser)       // opens the sign-in page in the phone's own browser
    implementation(libs.androidx.core)
    implementation(libs.kotlinx.coroutines)

    testImplementation(libs.junit)
    testImplementation(libs.robolectric)

    androidTestImplementation(libs.androidx.test.rules)
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.androidx.test.uiautomator)
    androidTestImplementation(libs.junit)
    androidTestImplementation(libs.kotlinx.coroutines)
}
