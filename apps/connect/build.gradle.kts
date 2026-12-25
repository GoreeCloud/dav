// SPDX-License-Identifier: GPL-3.0-only
buildscript {
    // The Android plugin asks for older ones, which have known vulnerabilities.
    // They are only used to build, and are not in the app.
    configurations.named("classpath") {
        resolutionStrategy.force(
            "com.google.guava:guava:33.7.2-jre",
            "org.apache.commons:commons-lang3:3.18.0",
            "org.apache.httpcomponents:httpclient:4.5.14",
            "org.bitbucket.b_c:jose4j:0.9.6",
            "org.bouncycastle:bcpkix-jdk18on:1.86",
            "org.bouncycastle:bcprov-jdk18on:1.86",
            "org.bouncycastle:bcutil-jdk18on:1.86",
            "org.jdom:jdom2:2.0.6.1"
        )
    }
}

plugins {
    // The same version for every part.
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.android.library) apply false
    // Also sets the version of the Kotlin compiler. Without it the older one of the Android plugin is used.
    alias(libs.plugins.compose.compiler) apply false
}
