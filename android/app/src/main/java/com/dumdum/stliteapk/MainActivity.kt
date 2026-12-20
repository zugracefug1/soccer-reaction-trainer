// =====================================================================
// Streamlit 앱 APK (폰 안에서 실행) - MainActivity.kt
// 버전: 1.0.0 (2026-12-20)
//
// 현재 기능
//  · 앱 안에 들어 있는 Streamlit 앱(stlite, 파이썬을 폰 브라우저 엔진에서 실행)을 전체 화면 WebView로 띄움
//    - 파일은 APK의 assets/www 에서 https://appassets.androidplatform.net/www/ 주소로 바로 읽음 (인터넷 필요 없음)
//    - wasm·mjs 같은 파일 종류를 정확히 알려 주고, 작업자(worker)가 읽을 수 있게 CORS 허용
//  · 파일 올리기(파일 선택 창), 마이크 권한(녹음), 다운로드(다운로드 폴더에 저장)
//  · 마지막 주소 뒤 ?값 을 기억했다가 다시 켤 때 이어서 열기 (회화 킥오프 진도처럼 주소에 담긴 값 유지)
//  · 앱에 비밀값 설정이 있으면 아이콘 길게 누르기 → "설정 다시 하기" 바로가기
//  · 다른 사이트 링크는 폰 브라우저로 열기, 뒤로 가기, 상단·하단 시스템 바에 안 가리게 여백
//
// 변경 이력
//  - 1.0.0 (2026-12-20) 첫 버전
// =====================================================================
package com.dumdum.stliteapk

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.ContentValues
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ShortcutInfo
import android.content.pm.ShortcutManager
import android.graphics.Color
import android.graphics.drawable.Icon
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.MediaStore
import android.util.Base64
import android.util.Log
import android.view.View
import android.view.WindowInsets
import android.webkit.ConsoleMessage
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.Toast
import java.io.ByteArrayInputStream
import java.io.FileNotFoundException

class MainActivity : Activity() {

    companion object {
        const val TAG = "StliteApk"
        const val HOST = "appassets.androidplatform.net"
        const val BASE = "https://$HOST/www/"
        const val PREFS = "stlite_apk"
        const val KEY_QUERY = "last_query"
        const val EXTRA_SETUP = "open_setup"
        const val REQ_FILE = 1001
        const val REQ_MIC = 1002

        private val MIME = mapOf(
            "html" to "text/html", "htm" to "text/html",
            "js" to "application/javascript", "mjs" to "application/javascript",
            "css" to "text/css", "json" to "application/json", "map" to "application/json",
            "wasm" to "application/wasm", "zip" to "application/zip", "whl" to "application/zip",
            "gz" to "application/gzip", "tar" to "application/x-tar",
            "txt" to "text/plain", "py" to "text/plain", "md" to "text/plain", "toml" to "text/plain",
            "csv" to "text/csv", "svg" to "image/svg+xml", "png" to "image/png",
            "jpg" to "image/jpeg", "jpeg" to "image/jpeg", "gif" to "image/gif", "webp" to "image/webp",
            "ico" to "image/x-icon", "woff2" to "font/woff2", "woff" to "font/woff", "ttf" to "font/ttf",
            "mp3" to "audio/mpeg", "wav" to "audio/wav", "parquet" to "application/octet-stream",
        )
    }

    private lateinit var web: WebView
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var pendingPermission: PermissionRequest? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)

        val root = FrameLayout(this)
        root.setBackgroundColor(Color.WHITE)
        web = WebView(this)
        root.addView(web, FrameLayout.LayoutParams(-1, -1))
        setContentView(root)
        applyInsets(root)

        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            mediaPlaybackRequiresUserGesture = false
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            cacheMode = WebSettings.LOAD_DEFAULT
            textZoom = 100
        }
        web.addJavascriptInterface(Bridge(), "AndroidApp")
        web.webViewClient = AssetClient()
        web.webChromeClient = Chrome()

        if (BuildConfig.HAS_SETUP) addSetupShortcut()
        web.loadUrl(startUrl(intent))
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.getBooleanExtra(EXTRA_SETUP, false)) web.loadUrl(startUrl(intent))
    }

    private fun startUrl(intent: Intent?): String {
        if (intent?.getBooleanExtra(EXTRA_SETUP, false) == true) return BASE + "index.html?setup=1"
        val q = getSharedPreferences(PREFS, MODE_PRIVATE).getString(KEY_QUERY, null)
        return BASE + "index.html" + (if (!q.isNullOrEmpty()) "?$q" else "")
    }

    override fun onPause() {
        super.onPause()
        // 주소 뒤 ?값 (예: 진도 s=...) 을 기억 - setup 화면 주소는 기억하지 않음
        val url = web.url ?: return
        val uri = Uri.parse(url)
        if (uri.host == HOST) {
            val q = uri.encodedQuery ?: ""
            if (!q.contains("setup=1")) {
                getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString(KEY_QUERY, q).apply()
            }
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (web.canGoBack()) web.goBack() else super.onBackPressed()
    }

    // 안드로이드 15부터 화면이 시스템 바 밑까지 그려져서, 그만큼 여백을 줌
    private fun applyInsets(root: View) {
        root.setOnApplyWindowInsetsListener { v, insets ->
            if (Build.VERSION.SDK_INT >= 30) {
                val b = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.ime())
                v.setPadding(b.left, b.top, b.right, b.bottom)
            } else {
                @Suppress("DEPRECATION")
                v.setPadding(insets.systemWindowInsetLeft, insets.systemWindowInsetTop,
                    insets.systemWindowInsetRight, insets.systemWindowInsetBottom)
            }
            insets
        }
    }

    private fun addSetupShortcut() {
        try {
            val sm = getSystemService(ShortcutManager::class.java) ?: return
            val i = Intent(this, MainActivity::class.java).apply {
                action = Intent.ACTION_VIEW
                putExtra(EXTRA_SETUP, true)
            }
            val s = ShortcutInfo.Builder(this, "setup")
                .setShortLabel("설정 다시 하기")
                .setIcon(Icon.createWithResource(this, R.mipmap.ic_launcher))
                .setIntent(i)
                .build()
            sm.dynamicShortcuts = listOf(s)
        } catch (e: Exception) {
            Log.w(TAG, "shortcut", e)
        }
    }

    // ------------------------------------------------------------- 파일 읽어 주기
    inner class AssetClient : WebViewClient() {
        override fun shouldInterceptRequest(view: WebView, req: WebResourceRequest): WebResourceResponse? {
            val uri = req.url
            if (uri.host != HOST) return null
            var path = (uri.path ?: "/").removePrefix("/")
            if (path == "www" || path == "www/") path = "www/index.html"
            if (!path.startsWith("www/")) return notFound()
            val ext = path.substringAfterLast('.', "").lowercase()
            val mime = MIME[ext] ?: "application/octet-stream"
            val text = mime.startsWith("text/") || mime == "application/javascript" || mime == "application/json"
            return try {
                val stream = assets.open(path)
                WebResourceResponse(mime, if (text) "utf-8" else null, 200, "OK", headers(), stream)
            } catch (e: FileNotFoundException) {
                Log.w(TAG, "404 $path")
                notFound()
            } catch (e: Exception) {
                Log.w(TAG, "asset $path", e)
                notFound()
            }
        }

        private fun headers() = mapOf(
            "Access-Control-Allow-Origin" to "*",
            "Cross-Origin-Resource-Policy" to "cross-origin",
            "Cache-Control" to "no-cache",
        )

        private fun notFound() = WebResourceResponse("text/plain", "utf-8", 404, "Not Found", headers(),
            ByteArrayInputStream(ByteArray(0)))

        override fun shouldOverrideUrlLoading(view: WebView, req: WebResourceRequest): Boolean {
            val uri = req.url
            if (uri.host == HOST) return false
            if (uri.scheme == "http" || uri.scheme == "https" || uri.scheme == "mailto" || uri.scheme == "tel") {
                try { startActivity(Intent(Intent.ACTION_VIEW, uri)) } catch (_: Exception) {}
                return true
            }
            return true
        }
    }

    // ------------------------------------------------------------- 파일 선택·마이크·로그
    inner class Chrome : WebChromeClient() {
        override fun onShowFileChooser(
            view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams
        ): Boolean {
            fileCallback?.onReceiveValue(null)
            fileCallback = callback
            return try {
                val i = params.createIntent()
                if (params.mode == FileChooserParams.MODE_OPEN_MULTIPLE) {
                    i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                }
                startActivityForResult(i, REQ_FILE)
                true
            } catch (e: Exception) {
                fileCallback = null
                false
            }
        }

        override fun onPermissionRequest(request: PermissionRequest) {
            runOnUiThread {
                val wantsMic = request.resources.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)
                if (!wantsMic) { request.deny(); return@runOnUiThread }
                if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                    request.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                } else {
                    pendingPermission = request
                    requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC)
                }
            }
        }

        override fun onConsoleMessage(m: ConsoleMessage): Boolean {
            Log.i(TAG, "console ${m.messageLevel()}: ${m.message()} (${m.sourceId()}:${m.lineNumber()})")
            return true
        }
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ_FILE) return
        val cb = fileCallback ?: return
        fileCallback = null
        if (resultCode != RESULT_OK || data == null) { cb.onReceiveValue(null); return }
        val clip = data.clipData
        val uris = if (clip != null) {
            Array(clip.itemCount) { clip.getItemAt(it).uri }
        } else {
            data.data?.let { arrayOf(it) } ?: emptyArray()
        }
        cb.onReceiveValue(if (uris.isEmpty()) null else uris)
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, results: IntArray) {
        super.onRequestPermissionsResult(code, perms, results)
        if (code != REQ_MIC) return
        val req = pendingPermission ?: return
        pendingPermission = null
        if (results.isNotEmpty() && results[0] == PackageManager.PERMISSION_GRANTED) {
            req.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
        } else {
            req.deny()
            Toast.makeText(this, "마이크 권한이 없어서 녹음을 할 수 없어요", Toast.LENGTH_SHORT).show()
        }
    }

    // ------------------------------------------------------------- 화면(자바스크립트) → 앱
    inner class Bridge {
        /** 다운로드 버튼으로 받은 파일을 폰의 다운로드 폴더에 저장 */
        @JavascriptInterface
        fun saveFile(name: String, mime: String, base64: String) {
            try {
                val bytes = Base64.decode(base64, Base64.DEFAULT)
                val safe = name.replace(Regex("[\\\\/:*?\"<>|]"), "_").ifBlank { "download" }
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, safe)
                    put(MediaStore.Downloads.MIME_TYPE, mime.ifBlank { "application/octet-stream" })
                }
                val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                    ?: throw IllegalStateException("insert failed")
                contentResolver.openOutputStream(uri)!!.use { it.write(bytes) }
                Log.i(TAG, "saved file $safe (${bytes.size} bytes)")
                runOnUiThread {
                    Toast.makeText(this@MainActivity, "다운로드 폴더에 저장했어요: $safe", Toast.LENGTH_LONG).show()
                }
            } catch (e: Exception) {
                Log.w(TAG, "saveFile", e)
                runOnUiThread {
                    Toast.makeText(this@MainActivity, "파일을 저장하지 못했어요", Toast.LENGTH_SHORT).show()
                }
            }
        }

        /** 설정 화면 다시 열기 (설정 화면의 버튼용) */
        @JavascriptInterface
        fun reloadApp() {
            runOnUiThread {
                getSharedPreferences(PREFS, MODE_PRIVATE).edit().remove(KEY_QUERY).apply()
                web.loadUrl(BASE + "index.html")
            }
        }
    }
}
