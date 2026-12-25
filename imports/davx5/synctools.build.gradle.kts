/*
 * Copyright © All Contributors. See LICENSE and AUTHORS in the root directory for details.
 */

plugins {
    alias(libs.plugins.android.library)
}

android {
    namespace = "at.bitfire.synctools"
    // GoreeCloud: these came from a build plugin that all parts of DAVx5 share.
    compileSdk { version = release(37) { minorApiLevel = 2 } }
    compileOptions { isCoreLibraryDesugaringEnabled = true }

    defaultConfig {
        minSdk = 26
        testInstrumentationRunner = "at.bitfire.synctools.CustomAndroidTestRunner"

        buildConfigField("String", "version_ical4j", "\"${libs.versions.ical4j.get()}\"")

        aarMetadata {
            minCompileSdk = 29
        }
    }

    buildFeatures {
        buildConfig = true
    }
    testFixtures {
        enable = true
    }

    sourceSets {
        getByName("main") {
            java.directories += "opentasks-contract/src/main/java"
        }
    }

    packaging {
        resources {
            excludes += listOf("META-INF/DEPENDENCIES", "META-INF/LICENSE", "META-INF/*.md")
            excludes += listOf("LICENSE", "META-INF/LICENSE.txt", "META-INF/NOTICE.txt")
        }
    }

    buildTypes {
        release {
            // Android libraries shouldn't be minified:
            // https://developer.android.com/studio/projects/android-library#Considerations
            isMinifyEnabled = false
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))

            // These ProGuard/R8 rules will be included in the final APK.
            consumerProguardFiles("consumer-rules.pro")
        }
    }

    lint {
        disable += listOf("AllowBackup", "InvalidPackage")
    }

    testOptions {
        unitTests {
            isIncludeAndroidResources = true
            all { test ->
                test.maxHeapSize = "2g"
                // Robolectric needs these since Java 17.
                for (name in listOf("java.lang", "java.util", "java.io", "java.net", "java.security", "java.text", "jdk.internal.access"))
                    test.jvmArgs("--add-opens=java.base/$name=ALL-UNNAMED")
                test.jvmArgs("--add-opens=java.desktop/java.awt.font=ALL-UNNAMED", "--add-opens=jdk.compiler/com.sun.tools.javac.api=ALL-UNNAMED")
            }
        }
    }
}

java { toolchain { languageVersion = JavaLanguageVersion.of(21) } }

dependencies {
    coreLibraryDesugaring(libs.android.desugaring)
    constraints {
        // GoreeCloud: ez-vcard asks for older ones, which have known vulnerabilities.
        // As "api", so that everything that uses this part gets the newer ones too.
        for ((name, version) in listOf("com.fasterxml.jackson.core:jackson-core" to "2.21.7",
                "org.freemarker:freemarker" to "2.3.35", "org.jsoup:jsoup" to "1.23.2"))
            api(name) { version { strictly(version) } }
    }

    implementation(libs.kotlin.stdlib)

    implementation(libs.androidx.annotation)
    implementation(libs.androidx.core)
    implementation(libs.guava)
    implementation(libs.kotlinx.coroutines)

    // ical4j/ez-vcard
    api(libs.ical4j.fork)
    implementation(libs.slf4j.jdk)       // ical4j uses slf4j, this module uses java.util.Logger
    api(libs.ezvcard)

    // useful annotations
    compileOnly(libs.spotbugs.annotations)

    // force some versions for compatibility with our minSdk level (see version catalog for details)
    implementation(libs.commons.codec)
    implementation(libs.commons.lang)

    // test fixtures
    testFixturesApi(libs.kotest.assertions.core)
    testFixturesImplementation(libs.androidx.test.rules)

    // instrumented tests
    androidTestImplementation(libs.androidx.test.rules)
    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.kotest.assertions.core)
    androidTestImplementation(libs.kotlinx.coroutines.test)
    androidTestImplementation(libs.mockk.android)

    // unit tests
    testImplementation(libs.junit)
    testImplementation(libs.kotest.assertions.core)
    testImplementation(libs.kotlin.test)
    testImplementation(libs.kotlinx.coroutines.test)
    testImplementation(libs.mockk)
    testImplementation(libs.robolectric)
}

tasks.withType<Test>().configureEach {
    // activate verbose logging for tests
    systemProperty("java.util.logging.config.file", "$projectDir/src/test/resources/logging.properties")

    options {
        // Prevent Robolectric from instrumenting ical4j classes to avoid problems with registering
        // ical4j's ZoneRulesProviderImpl more than once with Java's ZoneRulesProvider.
        systemProperty("org.robolectric.packagesToNotAcquire", "net.fortuna.ical4j")
    }
}
