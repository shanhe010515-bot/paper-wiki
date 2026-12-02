plugins {
    id("com.android.application")
}

android {
    namespace = "com.paperwiki.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.paperwiki.app"
        minSdk = 24
        targetSdk = 34
        versionCode = 1
        versionName = "3.0.0"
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
}

dependencies {
}
