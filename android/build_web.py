"""
Streamlit 앱 APK (폰 안에서 실행) - build_web.py
버전: 1.0.0 (2026-12-20)

하는 일 (GitHub Actions 에서 실행)
  1) 저장소의 Streamlit 앱 파일을 임시 폴더로 복사 (android/·.github·비밀값 파일·apk.json 의 exclude 는 뺌)
  2) requirements.txt 를 폰용으로 정리 (apk.json 의 dropRequirements 는 빼고, '; 조건' 은 지움)
  3) stlite 로 "인터넷 없이 도는" 웹 앱 폴더를 만듦 → android/app/src/main/assets/www
     (Streamlit 화면 + Pyodide 파이썬 + 필요한 파이썬 패키지까지 모두 들어감)
  4) 시작 화면(shell/index.html)에 앱 파일 목록·설정 항목·.streamlit/config.toml 테마를 채워 넣음
  5) .map 파일 같은 필요 없는 파일을 지워 APK 크기를 줄임

실행: python android/build_web.py   (저장소 맨 위 폴더에서)
필요: node 22, npm (android/.tool 에 @stlite/cli·@stlite/browser 를 받아 씀)

변경 이력
  - 1.0.0 (2026-12-20) 첫 버전
"""

import fnmatch
import json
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
            if name in drop or name == "streamlit":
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
