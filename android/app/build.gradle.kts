// =====================================================================
// Streamlit 앱 APK (폰 안에서 실행) - 앱 빌드 설정
// 앱 이름·아이디·버전은 android/apk.json 에서 읽어요 (앱마다 그 파일만 다름).
// 서명 키: 저장소에 넣지 않음. GitHub Actions 가 비밀값(APK_KEYSTORE_B64) 또는 Actions 캐시에서
//          android/release.keystore 로 꺼내 씀 (늘 같은 키라서 새 APK를 덮어 설치할 수 있음)
// =====================================================================
import groovy.json.JsonSlurper

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

@Suppress("UNCHECKED_CAST")
val apk = JsonSlurper().parse(rootProject.file("apk.json")) as Map<String, Any?>
val buildNo = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()

android {
    namespace = "com.dumdum.stliteapk"
    compileSdk = 35

    defaultConfig {
        applicationId = apk["appId"] as String
        minSdk = 29          // Android 10 이상
        targetSdk = 35
        versionCode = buildNo
        versionName = apk["version"] as String
        resValue("string", "app_name", apk["name"] as String)
        buildConfigField("boolean", "HAS_SETUP", if (apk["setup"] != null) "true" else "false")
    }

    signingConfigs {
        create("fixed") {
            val pass = System.getenv("APK_KS_PASS") ?: "android"
            storeFile = rootProject.file("release.keystore")
            storePassword = pass
            keyAlias = "app"
            keyPassword = pass
        }
    }

    buildTypes {
        getByName("release") {
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("fixed")
        }
        getByName("debug") {
            signingConfig = signingConfigs.getByName("fixed")
        }
    }

    buildFeatures {
        buildConfig = true
    }

    // 파이썬 실행 파일(wasm·zip·whl)을 압축하지 않고 넣어 켜는 속도를 아낌
    androidResources {
        noCompress += listOf("wasm", "zip", "whl", "gz", "parquet")
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
    lint {
        abortOnError = false
        checkReleaseBuilds = false
    }
}
