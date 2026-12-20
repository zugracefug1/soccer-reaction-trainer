"""
Streamlit 앱 APK (폰 안에서 실행) - ci_test.py
버전: 1.0.0 (2026-12-20)

하는 일 (GitHub Actions 의 안드로이드 에뮬레이터에서 실행)
  1) 시험용(debug) APK 를 설치하고 켬
  2) WebView 개발자 도구 연결(adb forward)로 화면 상태를 읽음
  3) 앱에 처음 설정 화면이 있으면 그 화면을 찍고, apk.json 의 testValues(가짜 시험값)를 넣어 시작
  4) Streamlit 화면이 뜰 때까지 기다리며 오류(빨간 예외 상자)가 있는지 확인
  5) 화면 사진(screens/*.png)·로그(screens/log.txt)·요약(screens/result.json)을 남김
  성공 조건: Streamlit 화면이 뜨고, 예외 상자가 없고, 앱 글자가 보임

실행: python3 android/ci_test.py <debug.apk>

변경 이력
  - 1.0.0 (2026-12-20) 첫 버전
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import websocket  # websocket-client

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "android" / "apk.json").read_text(encoding="utf-8"))
APP_ID = CFG["appId"]
OUT = ROOT / "screens"
OUT.mkdir(exist_ok=True)
LOG: list[str] = []


def log(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    LOG.append(s)


def adb(*args, check=False):
    r = subprocess.run(["adb", *args], capture_output=True, text=True, check=check)
    return (r.stdout or "").strip()


def screenshot(name):
    path = OUT / f"{name}.png"
    with open(path, "wb") as f:
        subprocess.run(["adb", "exec-out", "screencap", "-p"], stdout=f, check=False)
    log("screenshot", name)
    # 로그에서도 볼 수 있게 작은 JPEG 를 base64 로 찍어 둠 (Actions 로그만 읽을 수 있을 때용)
    try:
        import base64
        import io
        from PIL import Image
        im = Image.open(path).convert("RGB")
        im.thumbnail((360, 800))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=60)
        print(f"@@IMG {name} " + base64.b64encode(buf.getvalue()).decode(), flush=True)
    except Exception as e:  # noqa: BLE001
        log("thumb fail", e)


class Page:
    def __init__(self):
        self.ws = None
        self.n = 0

    def connect(self, timeout=90):
        end = time.time() + timeout
        while time.time() < end:
            pid = adb("shell", "pidof", APP_ID)
            if pid:
                adb("forward", "tcp:9222", f"localabstract:webview_devtools_remote_{pid.split()[0]}")
                try:
                    pages = json.load(urllib.request.urlopen("http://127.0.0.1:9222/json", timeout=5))
                    for p in pages:
                        if p.get("type") == "page" and "appassets" in p.get("url", ""):
                            self.ws = websocket.create_connection(p["webSocketDebuggerUrl"], timeout=30,
                                                                  suppress_origin=True)
                            log("connected", p["url"])
                            return True
                except Exception as e:  # noqa: BLE001
                    log("waiting devtools:", e)
            time.sleep(3)
        return False

    def eval(self, expr):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": "Runtime.evaluate",
                                 "params": {"expression": expr, "returnByValue": True, "awaitPromise": True}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                res = msg.get("result", {}).get("result", {})
                return res.get("value")


STATE_JS = r"""
(() => {
  const q = (s) => document.querySelector(s);
  const exc = [...document.querySelectorAll('[data-testid="stException"]')].map(e => e.innerText.slice(0, 600));
  const main = q('[data-testid="stMain"]') || q('section.main') || q('[data-testid="stAppViewContainer"]');
  const iframes = [...document.querySelectorAll('iframe')].length;
  return JSON.stringify({
    url: location.href,
    setup: !!(q('#setup') && !q('#setup').hidden),
    app: !!q('[data-testid="stApp"]'),
    running: !!q('[data-testid="stStatusWidget"]'),
    exc,
    iframes,
    text: (main ? main.innerText : document.body.innerText).slice(0, 700),
    body: document.body.innerText.slice(0, 300),
  });
})()
"""


def main():
    apk = sys.argv[1]
    log("install", apk, adb("install", "-r", "-g", apk))
    adb("shell", "am", "start", "-n", f"{APP_ID}/com.dumdum.stliteapk.MainActivity")
    page = Page()
    if not page.connect():
        log("FAIL: devtools not reachable")
        return finish(False, {})

    # 처음 설정 화면이 뜨는지 또는 앱이 불러와지기 시작하는지 잠깐 기다림
    st = {}
    for _ in range(30):
        time.sleep(1)
        try:
            st = json.loads(page.eval(STATE_JS))
        except Exception:  # noqa: BLE001
            continue
        if st["setup"] or st["app"]:
            break
    if st.get("setup"):
        screenshot("01_setup")
        vals = CFG.get("testValues", {})
        page.eval(f"localStorage.setItem('apk_setup_v1', {json.dumps(json.dumps(vals))}); location.replace('index.html'); 1")
        log("filled setup with test values", list(vals))
        time.sleep(3)

    t0 = time.time()
    stable = 0
    last = {}
    shot = 0
    while time.time() - t0 < 300:
        try:
            st = json.loads(page.eval(STATE_JS))
        except Exception as e:  # noqa: BLE001
            log("eval error", e)
            time.sleep(5)
            continue
        last = st
        log(f"[{int(time.time()-t0)}s] app={st['app']} running={st['running']} exc={len(st['exc'])} "
            f"text={st['text'][:80]!r} body={st.get('body', '')[:120]!r}")
        if st["exc"]:
            break
        if "Error during booting" in st.get("body", "") or "Error" in st.get("body", "")[:40]:
            full = page.eval("document.body.innerText.slice(0, 6000)")
            log("BOOT ERROR:\n" + str(full))
            last["boot_error"] = str(full)[:3000]
            break
        if st["app"] and not st["running"] and len(st["text"].strip()) > 5:
            stable += 1
            if stable >= 3:
                break
        else:
            stable = 0
        if int(time.time() - t0) // 60 > shot:
            shot += 1
            screenshot(f"02_wait_{shot}")
        time.sleep(5)

    time.sleep(4)
    screenshot("03_app")
    # apk.json 의 testLogin 이 있으면 로그인까지 해 보고 다음 화면을 찍음
    tl = CFG.get("testLogin")
    if tl and last.get("app") and not last.get("exc"):
        js = """(() => {
          const setv = (el, v) => { const d = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value');
            d.set.call(el, v); el.dispatchEvent(new Event('input', {bubbles: true})); };
          const t = document.querySelector('[data-testid="stTextInput"] input[type="text"]');
          const p = document.querySelector('input[type="password"]');
          if (%s && t) setv(t, %s);
          if (p) setv(p, %s);
          setTimeout(() => { const b = document.querySelector('[data-testid="stFormSubmitButton"] button') ||
            [...document.querySelectorAll('button')].find(x => /로그인|입장|시작/.test(x.innerText));
            if (b) b.click(); }, 500);
          return !!p; })()""" % (json.dumps(bool(tl.get("user"))), json.dumps(tl.get("user", "")),
                                 json.dumps(tl.get("password", "")))
        log("login attempt:", page.eval(js))
        time.sleep(25)
        st2 = json.loads(page.eval(STATE_JS))
        log("after login:", st2["text"][:300], "exc:", st2["exc"])
        screenshot("04_after_login")
        last["after_login"] = st2
        if st2["exc"]:
            last["exc"] = st2["exc"]

    # 다운로드 버튼이 있으면 하나 눌러서 폰에 저장되는지 확인
    if last.get("app") and not last.get("exc"):
        n = page.eval("""(() => { const b = document.querySelector('[data-testid="stDownloadButton"] button');
            if (!b) return 0; b.click(); return 1; })()""")
        if n:
            time.sleep(8)
            saved = "saved file" in subprocess.run(["adb", "logcat", "-d", "-s", "StliteApk:I"],
                                                   capture_output=True, text=True).stdout
            log("download button test:", "saved" if saved else "NOT saved")
            last["download_saved"] = saved
    ok = bool(last.get("app")) and not last.get("exc") and stable >= 3
    return finish(ok, last)


def finish(ok, last):
    logcat = subprocess.run(["adb", "logcat", "-d", "-s", "StliteApk:*", "chromium:*"],
                            capture_output=True, text=True).stdout
    (OUT / "logcat.txt").write_text(logcat[-200000:], encoding="utf-8")
    lines = [ln for ln in logcat.splitlines() if "console" in ln or "chromium" in ln]
    print("---- logcat (마지막 120줄) ----")
    for ln in lines[-120:]:
        print(ln[:400])
    (OUT / "log.txt").write_text("\n".join(LOG), encoding="utf-8")
    (OUT / "result.json").write_text(json.dumps({"ok": ok, "last": last}, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    summ = os.environ.get("GITHUB_STEP_SUMMARY")
    if summ:
        with open(summ, "a", encoding="utf-8") as f:
            f.write(f"## 에뮬레이터 시험: {'성공' if ok else '실패'}\n\n")
            f.write("```\n" + json.dumps(last, ensure_ascii=False, indent=1)[:3000] + "\n```\n")
    log("RESULT", "OK" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
