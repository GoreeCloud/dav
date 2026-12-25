// SPDX-License-Identifier: GPL-3.0-only
pluginManagement {
    repositories {
        google()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode = RepositoriesMode.FAIL_ON_PROJECT_REPOS
    repositories {
        google()
        mavenCentral()
        // Only for the libraries that the authors of DAVx5 publish there.
        exclusiveContent {
            forRepository { maven("https://jitpack.io") }
            filter { includeGroupByRegex("com\\.github\\.bitfire(AT|at)") }
        }
    }
}

rootProject.name = "dav-connect"

if (!file("synctools/build.gradle.kts").exists())
    error("The reused parts of DAVx5 are missing. Run imports/davx5/prepare.sh first.")
include(":synctools", ":engine", ":app", ":gc-ui-compose")
project(":gc-ui-compose").projectDir = file("vendor/gc-ui/gc-ui-compose")
