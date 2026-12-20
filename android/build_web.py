"""
Streamlit 앱 APK (폰 안에서 실행) - build_web.py
버전: 1.0.0 (2026-12-20)

하는 일 (GitHub Actions 에서 실행)
  1) 저장소의 Streamlit 앱 파일을 임시 폴더로 복사 (android/·.github·비밀값 파일·apk.json 의 exclude 는 뺌)
  2) requirements.txt 를 폰용으로 정리 (apk.json 의 dropRequirements 는 빼고, '; 조건' 은 지움)
     vendorWheels 에 적은 패키지는 의존성 없이 받아 앱 폴더에 직접 풀어 넣음 (streamlit 을 다시 깔려는 패키지용)
  3) stlite 로 "인터넷 없이 도는" 웹 앱 폴더를 만듦 → android/app/src/main/assets/www
     (Streamlit 화면 + Pyodide 파이썬 + 필요한 파이썬 패키지까지 모두 들어감)
  4) 시작 화면(shell/index.html)에 앱 파일 목록·설정 항목·.streamlit/config.toml 테마를 채워 넣음
  5) .map 파일 같은 필요 없는 파일을 지워 APK 크기를 줄임
  ※ 커스텀 컴포넌트 화면(html)은 stlite 에서 srcdoc 로 열려 옆 파일(<script src>, 그림)을 제때 못 읽으므로,
     폰용 복사본에서만 그 파일들을 html 안에 직접 넣음 (저장소의 원본 파일은 그대로)

실행: python android/build_web.py   (저장소 맨 위 폴더에서)
필요: node 22, npm (android/.tool 에 @stlite/cli·@stlite/browser 를 받아 씀)

변경 이력
  - 1.0.0 (2026-12-20) 첫 버전
"""

import base64
import fnmatch
import json
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

STLITE_PKGS = ["@stlite/cli@0.5.3", "@stlite/browser@1.14.0"]
ROOT = Path(__file__).resolve().parent.parent
ANDROID = ROOT / "android"
OUT = ANDROID / "app" / "src" / "main" / "assets" / "www"
ALWAYS_EXCLUDE = [".git", ".github", "android", ".devcontainer", "__pycache__", ".streamlit/secrets.toml",
                  "*.pyc", ".gitignore", ".gitattributes"]


def excluded(rel: str, patterns: list[str]) -> bool:
    parts = rel.split("/")
    for p in patterns:
        if fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(parts[-1], p):
            return True
        if any(fnmatch.fnmatch("/".join(parts[: i + 1]), p) for i in range(len(parts))):
            return True
    return False


def stage_files(cfg: dict, stage: Path) -> None:
    patterns = ALWAYS_EXCLUDE + cfg.get("exclude", [])
    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel_dir = Path(dirpath).relative_to(ROOT).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = [d for d in dirnames if not excluded(f"{rel_dir}/{d}".lstrip("/"), patterns)]
        for fn in filenames:
            rel = f"{rel_dir}/{fn}".lstrip("/")
            if excluded(rel, patterns) or rel == "requirements.txt":
                continue
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(dirpath) / fn, dst)


SCRIPT_RE = re.compile(r'<script([^>]*?)\ssrc=["\']([^"\':]+?)["\']([^>]*)>\s*</script>', re.I)
CSS_LINK_RE = re.compile(r'<link([^>]*?)\shref=["\']([^"\':]+?\.css)["\']([^>]*)>', re.I)
URL_RE = re.compile(r'url\(\s*["\']?([^"\')\s:]+?\.(?:png|jpe?g|gif|svg|webp))["\']?\s*\)', re.I)
IMG_RE = re.compile(r'(<img[^>]*?\ssrc=)["\']([^"\':]+?\.(?:png|jpe?g|gif|svg|webp))["\']', re.I)


def data_uri(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def inline_html(stage: Path) -> None:
    """html 옆 파일(스크립트·CSS·그림)을 html 안에 넣음 (폰용 복사본만)."""
    for html_path in stage.rglob("*.html"):
        base = html_path.parent
        text = html_path.read_text(encoding="utf-8")
        orig = text

        def script(m):
            f = base / m.group(2)
            if not f.is_file():
                return m.group(0)
            code = f.read_text(encoding="utf-8").replace("</script", "<\\/script")
            return f"<script{m.group(1)}{m.group(3)}>\n{code}\n</script>"

        def css(m):
            f = base / m.group(2)
            if not f.is_file():
                return m.group(0)
            return "<style>\n" + f.read_text(encoding="utf-8") + "\n</style>"

        def url(m):
            f = base / m.group(1)
            return f'url("{data_uri(f)}")' if f.is_file() else m.group(0)

        def img(m):
            f = base / m.group(2)
            return f'{m.group(1)}"{data_uri(f)}"' if f.is_file() else m.group(0)

        text = SCRIPT_RE.sub(script, text)
        text = CSS_LINK_RE.sub(css, text)
        text = URL_RE.sub(url, text)
        text = IMG_RE.sub(img, text)
        if text != orig:
            html_path.write_text(text, encoding="utf-8")
            print("inlined:", html_path.relative_to(stage).as_posix())


def vendor_wheels(cfg: dict, stage: Path) -> None:
    """streamlit 을 의존성으로 가진 패키지(예: streamlit-calendar)는 의존성 없이 받아 앱 폴더에 풀어 넣음."""
    pkgs = cfg.get("vendorWheels", [])
    if not pkgs:
        return
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([sys.executable, "-m", "pip", "download", "--no-deps", "--only-binary=:all:",
                        "-d", d, *pkgs], check=True)
        import zipfile
        for whl in Path(d).glob("*.whl"):
            with zipfile.ZipFile(whl) as z:
                for name in z.namelist():
                    if ".dist-info/" in name or name.endswith("/"):
                        continue
                    dst = stage / name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_bytes(z.read(name))
            print("vendored:", whl.name)


def write_requirements(cfg: dict, stage: Path) -> list[str]:
    src = ROOT / "requirements.txt"
    drop = {d.lower() for d in cfg.get("dropRequirements", [])}
    reqs = []
    if src.exists():
        for line in src.read_text(encoding="utf-8").splitlines():
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            line = line.split(";", 1)[0].strip()
            name = re.split(r"[<>=!~\[ ]", line, 1)[0].strip().lower()
            vendored = {v.lower() for v in cfg.get("vendorWheels", [])}
            if name in drop or name in vendored or name == "streamlit":
                continue
            reqs.append(line)
    reqs += cfg.get("addRequirements", [])
    (stage / "requirements.txt").write_text("\n".join(reqs) + "\n", encoding="utf-8")
    return reqs


def flatten(prefix: str, d: dict, out: dict) -> None:
    for k, v in d.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            flatten(key, v, out)
        else:
            out[key] = v


def streamlit_config() -> dict:
    p = ROOT / ".streamlit" / "config.toml"
    out: dict = {}
    if p.exists():
        flatten("", tomllib.loads(p.read_text(encoding="utf-8")), out)
    for k in ["server.headless", "server.port", "server.address", "server.maxUploadSize"]:
        out.pop(k, None)
    return out


def main() -> None:
    cfg = json.loads((ANDROID / "apk.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "app"
        stage.mkdir()
        stage_files(cfg, stage)
        vendor_wheels(cfg, stage)
        inline_html(stage)
        reqs = write_requirements(cfg, stage)
        print("requirements:", reqs)
        if OUT.exists():
            shutil.rmtree(OUT)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        tool = ANDROID / ".tool"
        tool.mkdir(exist_ok=True)
        if not (tool / "package.json").exists():
            (tool / "package.json").write_text('{"name":"apk-tool","private":true}', encoding="utf-8")
        subprocess.run(["npm", "install", "--no-audit", "--no-fund", *STLITE_PKGS], cwd=tool, check=True)
        cmd = [str(tool / "node_modules" / ".bin" / "stlite"), "web", str(stage), "-o", str(OUT),
               "--entrypoint", cfg.get("entrypoint", "app.py")]
        print("run:", " ".join(cmd), flush=True)
        subprocess.run(cmd, check=True, cwd=tool)

    files = sorted(p.relative_to(OUT / "app_files").as_posix()
                   for p in (OUT / "app_files").rglob("*") if p.is_file())
    files = [f for f in files if f != "requirements.txt"]
    shell_cfg = {
        "title": cfg["name"],
        "entrypoint": cfg.get("entrypoint", "app.py"),
        "files": files,
        "setup": cfg.get("setup"),
        "idbfs": cfg.get("idbfs", []),
        "streamlitConfig": streamlit_config(),
    }
    # 안드로이드 빌드가 .gz 로 끝나는 assets 를 다르게 다루므로 이름을 바꿔 둠
    snap = OUT / "site-packages-snapshot.tar.gz"
    if snap.exists():
        snap.rename(OUT / "site-packages-snapshot.tgz.bin")
    html = (ANDROID / "shell" / "index.html").read_text(encoding="utf-8")
    html = html.replace("__TITLE__", cfg["name"]).replace(
        "__CFG__", json.dumps(shell_cfg, ensure_ascii=False))
    (OUT / "index.html").write_text(html, encoding="utf-8")

    removed = 0
    for p in list(OUT.rglob("*.map")):
        removed += p.stat().st_size
        p.unlink()
    total = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file())
    print(f"app files: {len(files)}  removed maps: {removed/1e6:.1f}MB  www size: {total/1e6:.1f}MB")
    print("prebuilt packages:", (OUT / "prebuilt-packages.txt").read_text().split())


if __name__ == "__main__":
    sys.exit(main())
