#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""장윤이 게임 아케이드 (jangyoon-s-game) — 종단 제작-배포 파이프라인 (publish_game_pipeline.py).

입력(AI Studio Build ZIP / 로컬 Vite+Three.js 폴더 / 단일 HTML)부터
로컬 SSD 격리 빌드 -> Playwright 데스크톱·모바일 QA -> 실기 썸네일(thumb.svg) 생성 ->
games.json/menu.json/CHANGES.md 등록 -> 7대 메타데이터 동기화 -> 유닛테스트·무결성 게이트 ->
단일 커밋 원자적 푸시(main+master) -> GitHub About 카운터 갱신 -> GitHub Pages 실서버 확인까지
단일 명령으로 결정론적으로 실행한다.
"""

from __future__ import annotations

import argparse
import base64
import functools
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path

DEFAULT_REPO_ROOT = Path(__file__).resolve().parent.parent
GITHUB_REPO = "shinjaehyun20/jangyoon-s-game"
PAGES_BASE_URL = "https://shinjaehyun20.github.io/jangyoon-s-game"
HOOKS_DIR = ".githooks"
VISUAL_GATE_SCRIPT = Path(r"D:\workspace\tools\stack\verify_game_visuals.py")
SYNCED_METADATA_FILES = (
    "games.json",
    "menu.json",
    "README.md",
    "CATALOG.md",
    "STATUS.md",
    "sitemap.xml",
    "robots.txt",
    "llms.txt",
    "llms-full.txt",
    "docs/github-about.md",
    "index.html",
    "docs/assets/portfolio-hero.svg",
    "CHANGES.md",
)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_integrity import EXCLUDED_DIRS  # noqa: E402


def validate_slug(slug: str) -> str:
    """Validate URL-safe game slug and reject reserved repo directories."""
    cleaned = slug.strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,79}", cleaned):
        raise ValueError(f"Invalid slug '{slug}': use lowercase letters, digits, and hyphens only.")
    if cleaned in EXCLUDED_DIRS:
        raise ValueError(f"Slug '{cleaned}' collides with reserved directory.")
    return cleaned


def validate_korean_description(description: str) -> str:
    """Ensure catalog description is non-empty and contains Korean instructions."""
    cleaned = description.strip()
    if not cleaned or not re.search(r"[가-힣]", cleaned):
        raise ValueError("Description must be non-empty and contain Korean text ([가-힣]).")
    return cleaned


def sha256_file(path: Path) -> str:
    """Compute lowercase SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> tuple[str, list[str]]:
    """Verify ZIP integrity (SHA-256 + testzip) and extract with Zip Slip guard."""
    zip_path = zip_path.resolve(strict=True)
    digest = sha256_file(zip_path)
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    root = dest_dir.resolve()
    extracted: list[str] = []

    with zipfile.ZipFile(zip_path) as zf:
        bad = zf.testzip()
        if bad is not None:
            raise RuntimeError(f"Corrupt ZIP entry: {bad}")
        for member in zf.infolist():
            target = (root / member.filename).resolve()
            if not target.is_relative_to(root):
                raise ValueError(f"Blocked unsafe ZIP entry path: {member.filename}")
            zf.extract(member, root)
            extracted.append(member.filename)

    return digest, extracted


def ensure_vite_relative_base(src_dir: Path) -> bool:
    """Ensure vite.config.{ts,js,mts,mjs} defines `base: './'` for subpath hosting."""
    for name in ("vite.config.ts", "vite.config.js", "vite.config.mts", "vite.config.mjs"):
        cfg = src_dir / name
        if not cfg.is_file():
            continue
        text = cfg.read_text(encoding="utf-8")
        if re.search(r"""\bbase\s*:\s*['"]\.\/['"]""", text):
            return False
        if re.search(r"""\bbase\s*:\s*['"][^'"]*['"]""", text):
            updated = re.sub(r"""(\bbase\s*:\s*)['"][^'"]*['"]""", r"\1'./'", text, count=1)
            cfg.write_text(updated, encoding="utf-8")
            return True
        if "defineConfig" in text and "return {" in text:
            updated = text.replace("return {", "return {\n    base: './',", 1)
            cfg.write_text(updated, encoding="utf-8")
            return True
        m = re.search(r"defineConfig\s*\(\s*\{", text)
        if m:
            idx = m.end()
            updated = text[:idx] + "\n  base: './'," + text[idx:]
            cfg.write_text(updated, encoding="utf-8")
            return True
    return False


def scan_external_cdn(html_path: Path) -> list[str]:
    """Detect external HTTP(S) script/stylesheet links inside an HTML entry."""
    html = html_path.read_text(encoding="utf-8", errors="replace")
    hits = re.findall(
        r"""<(?:script|link)\b[^>]+(?:src|href)\s*=\s*['"](https?://[^'"]+)['"]""",
        html,
        flags=re.IGNORECASE,
    )
    return hits


def _run_cmd(cmd: list[str], cwd: Path, env: dict[str, str] | None = None, timeout: int = 300) -> str:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    combined = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{combined.strip()}")
    return combined.strip()


def _resolve_js_runner(prefer_bun: bool) -> tuple[str, str]:
    bun_bin = shutil.which("bun")
    npm_name = "npm.cmd" if os.name == "nt" else "npm"
    npm_bin = shutil.which(npm_name) or shutil.which("npm")
    if prefer_bun and bun_bin:
        return "bun", bun_bin
    if npm_bin:
        return "npm", npm_bin
    if bun_bin:
        return "bun", bun_bin
    raise RuntimeError("Neither bun nor npm was found on PATH.")


def _isolated_build_env(scratch_dir: Path) -> dict[str, str]:
    tmp_dir = scratch_dir / "build-tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(tmp_dir)
    env["npm_config_cache"] = str(tmp_dir / "npm-cache")
    return env


def build_source_to_folder(
    repo_root: Path,
    slug: str,
    *,
    source_zip: Path | None = None,
    source_dir: Path | None = None,
    source_html: Path | None = None,
    scratch_root: Path = Path(r"D:\workspace\runtime\tmp"),
    skip_lint: bool = False,
) -> dict:
    """Ingest ZIP/dir/single-HTML, build on isolated local SSD if Vite, and stage into repo_root/slug."""
    chosen = [x is not None for x in (source_zip, source_dir, source_html)]
    if sum(chosen) != 1:
        raise ValueError("Provide exactly one of --source-zip, --source-dir, or --source-html.")

    target_dir = repo_root / slug
    target_dir.mkdir(parents=True, exist_ok=True)
    work_dir = scratch_root / f"jangyoon-pipe-{slug}"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    info: dict = {"slug": slug, "target_dir": str(target_dir), "mode": ""}

    if source_html is not None:
        src_html = source_html.resolve(strict=True)
        shutil.copy2(src_html, target_dir / "index.html")
        info["mode"] = "single-html"
        info["source_sha256"] = sha256_file(src_html)
    else:
        src_work = work_dir / "src"
        if source_zip is not None:
            zip_sha, files = safe_extract_zip(source_zip, src_work)
            info["mode"] = "source-zip"
            info["source_sha256"] = zip_sha
            info["extracted_count"] = len(files)
        else:
            src_origin = source_dir.resolve(strict=True)
            shutil.copytree(src_origin, src_work, ignore=shutil.ignore_patterns("node_modules", "dist", ".git"))
            info["mode"] = "source-dir"

        pkg_json = src_work / "package.json"
        if pkg_json.is_file():
            pkg = json.loads(pkg_json.read_text(encoding="utf-8"))
            scripts = pkg.get("scripts", {})
            if "build" in scripts:
                info["vite_base_patched"] = ensure_vite_relative_base(src_work)
                env = _isolated_build_env(work_dir)
                runner_kind, runner_bin = _resolve_js_runner(prefer_bun=(src_work / "bun.lock").is_file())
                info["js_runner"] = runner_kind
                if runner_kind == "bun":
                    _run_cmd([runner_bin, "install"], cwd=src_work, env=env)
                    if not skip_lint and "lint" in scripts:
                        _run_cmd([runner_bin, "run", "lint"], cwd=src_work, env=env)
                    _run_cmd([runner_bin, "run", "build"], cwd=src_work, env=env)
                else:
                    if (src_work / "package-lock.json").is_file():
                        _run_cmd([runner_bin, "ci", "--no-audit", "--no-fund"], cwd=src_work, env=env)
                    else:
                        _run_cmd([runner_bin, "install", "--no-audit", "--no-fund"], cwd=src_work, env=env)
                    if not skip_lint and "lint" in scripts:
                        _run_cmd([runner_bin, "run", "lint"], cwd=src_work, env=env)
                    _run_cmd([runner_bin, "run", "build"], cwd=src_work, env=env)

                dist_dir = src_work / "dist"
                if not (dist_dir / "index.html").is_file():
                    raise RuntimeError(f"Build succeeded but dist/index.html missing in {dist_dir}")
                for item in dist_dir.iterdir():
                    dest_item = target_dir / item.name
                    if item.is_dir():
                        if dest_item.exists():
                            shutil.rmtree(dest_item)
                        shutil.copytree(item, dest_item)
                    else:
                        shutil.copy2(item, dest_item)
            else:
                raise RuntimeError("package.json exists without a 'build' script.")
        elif (src_work / "index.html").is_file():
            for item in src_work.iterdir():
                dest_item = target_dir / item.name
                if item.is_dir():
                    if dest_item.exists():
                        shutil.rmtree(dest_item)
                    shutil.copytree(item, dest_item)
                else:
                    shutil.copy2(item, dest_item)
        else:
            raise RuntimeError(f"Neither package.json nor index.html found in {src_work}")

    entry_html = target_dir / "index.html"
    if not entry_html.is_file() or entry_html.stat().st_size == 0:
        raise RuntimeError(f"Built entry HTML is missing or empty: {entry_html}")

    cdn_hits = scan_external_cdn(entry_html)
    if cdn_hits:
        raise RuntimeError(f"Disallowed external CDN references in {entry_html}: {cdn_hits}")

    info["entry_bytes"] = entry_html.stat().st_size
    info["entry_sha256"] = sha256_file(entry_html)
    return info


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def run_playwright_qa(
    repo_root: Path,
    slug: str,
    *,
    start_button_text: str = "",
    screenshot_out: Path | None = None,
) -> dict:
    """Verify built game locally over ephemeral HTTP at 1280x800 and 390x844."""
    from playwright.sync_api import sync_playwright

    handler = functools.partial(_QuietHandler, directory=str(repo_root))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    report: dict = {"port": port, "viewports": {}}
    try:
        base_url = f"http://127.0.0.1:{port}"
        game_url = f"{base_url}/{slug}/index.html"

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--use-gl=angle", "--use-angle=swiftshader"])
            try:
                for label, vp in [
                    ("desktop_1280x800", {"width": 1280, "height": 800}),
                    ("mobile_390x844", {"width": 390, "height": 844}),
                ]:
                    ctx = browser.new_context(viewport=vp)
                    page = ctx.new_page()
                    page_errors: list[str] = []
                    console_errors: list[str] = []
                    external_requests: list[str] = []
                    failed_requests: list[tuple[int, str]] = []

                    page.on("pageerror", lambda err: page_errors.append(str(err)))
                    page.on(
                        "console",
                        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
                    )
                    page.on(
                        "request",
                        lambda req: external_requests.append(req.url)
                        if not req.url.startswith((base_url, "data:", "blob:"))
                        else None,
                    )
                    page.on(
                        "response",
                        lambda res: failed_requests.append((res.status, res.url))
                        if res.status >= 400
                        else None,
                    )

                    resp = page.goto(game_url, wait_until="networkidle", timeout=30000)
                    page.wait_for_timeout(1200)

                    if label == "desktop_1280x800" and start_button_text:
                        btn = page.get_by_role("button", name=start_button_text).first
                        if btn.count() > 0:
                            btn.click()
                            page.wait_for_timeout(4200)

                    metrics = page.evaluate(
                        """() => {
                            const c = document.querySelector('canvas');
                            const r = c ? c.getBoundingClientRect() : null;
                            return {
                                scrollWidth: document.documentElement.scrollWidth,
                                innerWidth: window.innerWidth,
                                overflowX: document.documentElement.scrollWidth - window.innerWidth,
                                canvasWidth: r ? r.width : 0,
                                canvasHeight: r ? r.height : 0,
                                title: document.title
                            };
                        }"""
                    )

                    if label == "desktop_1280x800" and screenshot_out is not None:
                        screenshot_out.parent.mkdir(parents=True, exist_ok=True)
                        page.screenshot(path=str(screenshot_out))

                    vp_res = {
                        "http_status": resp.status if resp else None,
                        "metrics": metrics,
                        "page_errors": page_errors,
                        "console_errors": console_errors,
                        "external_requests": external_requests,
                        "failed_requests": failed_requests,
                    }
                    report["viewports"][label] = vp_res
                    ctx.close()

                    if vp_res["http_status"] != 200:
                        raise RuntimeError(f"{label} HTTP status {vp_res['http_status']}")
                    if metrics["overflowX"] > 0:
                        raise RuntimeError(f"{label} horizontal overflow {metrics['overflowX']}px")
                    if page_errors or console_errors:
                        raise RuntimeError(f"{label} runtime errors: page={page_errors}, console={console_errors}")
                    if external_requests:
                        raise RuntimeError(f"{label} external CDN requests blocked: {external_requests}")
                    if failed_requests:
                        raise RuntimeError(f"{label} failed asset requests: {failed_requests}")
            finally:
                browser.close()
    finally:
        httpd.shutdown()
        httpd.server_close()

    return report


def run_visual_hard_gate(source_dir: Path, gate_script: Path = VISUAL_GATE_SCRIPT) -> dict | None:
    """Run D:/workspace/tools/stack/verify_game_visuals.py when QA captures exist under source_dir."""
    qa_dir = source_dir / "qa-out"
    required = {
        "qa_report": qa_dir / "qa_report.json",
        "combat_img": qa_dir / "03-combat-desktop.png",
        "super_img": qa_dir / "04-super-desktop.png",
        "mobile_img": qa_dir / "05-combat-mobile.png",
    }
    if not gate_script.is_file() or not all(p.is_file() for p in required.values()):
        return None

    cmd = [
        sys.executable,
        "-B",
        str(gate_script),
        "--qa-report",
        str(required["qa_report"]),
        "--combat-img",
        str(required["combat_img"]),
        "--mobile-img",
        str(required["mobile_img"]),
        "--super-img",
        str(required["super_img"]),
        "--min-sep",
        "1.80",
        "--max-whiteout-pct",
        "12.0",
        "--require-edge-margin",
        "--min-edge-margin-px",
        "12",
        "--min-super-ring-gap-px",
        "6",
    ]
    sprites_dir = source_dir / "public" / "assets" / "sprites"
    if sprites_dir.is_dir():
        cmd.extend(["--sprites-dir", str(sprites_dir)])

    out = _run_cmd(cmd, cwd=source_dir, timeout=120)
    data = json.loads(out)
    if not data.get("ok"):
        raise RuntimeError(f"Visual hard gate failed: {data.get('errors')}")
    return data


def generate_thumb_svg(png_path: Path, out_svg: Path, *, badge: str, title_ko: str) -> int:
    """Create a validated 960x540 SVG thumbnail embedding a cropped WebP (or stdlib PNG fallback)."""
    try:
        from PIL import Image

        img = Image.open(png_path).convert("RGB")
        w, h = img.size
        target_aspect = 960 / 540
        crop_h = h
        crop_w = int(round(crop_h * target_aspect))
        if crop_w > w:
            crop_w = w
            crop_h = int(round(crop_w / target_aspect))
        left = max(0, (w - crop_w) // 2)
        top = max(0, (h - crop_h) // 2)
        cropped = img.crop((left, top, left + crop_w, top + crop_h)).resize((960, 540), Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        cropped.save(buf, format="WEBP", quality=88)
        mime, b64 = "image/webp", base64.b64encode(buf.getvalue()).decode("ascii")
    except ImportError:
        mime, b64 = "image/png", base64.b64encode(png_path.read_bytes()).decode("ascii")

    safe_badge = (
        badge.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )
    safe_title = (
        title_ko.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )

    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540" width="960" height="540">\n'
        '  <defs>\n'
        '    <linearGradient id="vignette" x1="0" y1="0" x2="0" y2="1">\n'
        '      <stop offset="0%" stop-color="#090d18" stop-opacity="0.25"/>\n'
        '      <stop offset="68%" stop-color="#090d18" stop-opacity="0.05"/>\n'
        '      <stop offset="100%" stop-color="#090d18" stop-opacity="0.72"/>\n'
        '    </linearGradient>\n'
        '    <linearGradient id="goldBadge" x1="0" y1="0" x2="1" y2="1">\n'
        '      <stop offset="0%" stop-color="#fde047"/>\n'
        '      <stop offset="100%" stop-color="#f59e0b"/>\n'
        '    </linearGradient>\n'
        '  </defs>\n'
        f'  <image href="data:{mime};base64,{b64}" x="0" y="0" width="960" height="540" preserveAspectRatio="xMidYMid slice"/>\n'
        '  <rect x="0" y="0" width="960" height="540" fill="url(#vignette)"/>\n'
        '  <rect x="28" y="26" width="144" height="44" rx="22" fill="url(#goldBadge)"/>\n'
        f'  <text x="100" y="55" text-anchor="middle" font-family="system-ui, -apple-system, sans-serif" font-size="21" font-weight="900" fill="#111827">{safe_badge}</text>\n'
        f'  <text x="48" y="492" font-family="system-ui, -apple-system, sans-serif" font-size="40" font-weight="900" fill="#ffffff" stroke="#0b0e17" stroke-width="6" paint-order="stroke">{safe_title}</text>\n'
        '</svg>\n'
    )
    out_svg.parent.mkdir(parents=True, exist_ok=True)
    out_svg.write_text(svg, encoding="utf-8")
    ET.parse(str(out_svg))
    return out_svg.stat().st_size


def register_catalog_entries(
    repo_root: Path,
    *,
    slug: str,
    title: str,
    title_ko: str,
    description: str,
    category: str,
    menu_group: str = "",
    collections: list[str] | None = None,
    spotlight: bool = True,
    created: str = "",
) -> int:
    """Register or update slug in games.json, menu.json (0 duplicates), and CHANGES.md."""
    slug = validate_slug(slug)
    description = validate_korean_description(description)
    created_str = created.strip() or datetime.now().strftime("%Y-%m-%d")

    games_path = repo_root / "games.json"
    menu_path = repo_root / "menu.json"
    changes_path = repo_root / "CHANGES.md"

    games = json.loads(games_path.read_text(encoding="utf-8"))
    entry = {
        "id": slug,
        "title": title.strip(),
        "title_ko": title_ko.strip(),
        "description": description,
        "category": category.strip(),
        "collections": collections if collections is not None else ["family"],
        "spotlight": bool(spotlight),
        "created": created_str,
        "thumbnail": f"{slug}/thumb.svg",
        "path": f"{slug}/index.html",
    }

    existing_idx = next((i for i, g in enumerate(games) if g.get("id") == slug), None)
    if existing_idx is not None:
        games[existing_idx] = entry
    else:
        games.insert(0, entry)
    games_path.write_text(json.dumps(games, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    total_games = len(games)

    target_group = menu_group.strip() or ("3d" if "3d" in category.lower() or "3d" in slug else "kids")
    menu = json.loads(menu_path.read_text(encoding="utf-8"))
    for section in menu:
        section["items"] = [it for it in section.get("items", []) if it.get("id") != slug]
    sec = next((s for s in menu if s.get("id") == target_group), None)
    if sec is None:
        sec = next((s for s in menu if s.get("id") == "kids"), menu[0])
    sec["items"].insert(0, {"id": slug, "title": title_ko.strip(), "path": f"{slug}/index.html"})
    menu_path.write_text(json.dumps(menu, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if changes_path.exists():
        changes_txt = changes_path.read_text(encoding="utf-8")
        if f"({slug})" not in changes_txt:
            header = f"## {created_str} — {title_ko.strip()} (총 {total_games}개)\n"
            bullet = f"- [{title_ko.strip()} ({slug})]({slug}/) — {description}\n\n"
            changes_path.write_text(header + bullet + changes_txt, encoding="utf-8")

    return total_games


def _ensure_hooks_path(repo_root: Path) -> None:
    hook = repo_root / HOOKS_DIR / "pre-push"
    if not hook.exists():
        return
    if os.name == "posix" and not os.access(hook, os.X_OK):
        hook.chmod(0o755)
    proc = subprocess.run(
        ["git", "--no-optional-locks", "config", "--local", "core.hooksPath"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or proc.stdout.strip() != HOOKS_DIR:
        _run_cmd(["git", "--no-optional-locks", "config", "--local", "core.hooksPath", HOOKS_DIR], cwd=repo_root)


def commit_and_push(
    repo_root: Path,
    slug: str,
    commit_message: str,
    total_games: int,
    *,
    no_push: bool = False,
    skip_about: bool = False,
    skip_live: bool = False,
) -> dict:
    """Commit game + synced metadata once, push main+master atomically, update About, verify live."""
    _ensure_hooks_path(repo_root)
    stage_targets = [slug, *SYNCED_METADATA_FILES]
    existing_targets = [t for t in stage_targets if (repo_root / t).exists()]
    _run_cmd(["git", "--no-optional-locks", "add", "--", *existing_targets], cwd=repo_root)

    status_out = _run_cmd(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "status", "--porcelain"], cwd=repo_root)
    staged_lines = [line for line in status_out.splitlines() if line and line[0] in ("A", "M", "R", "D")]
    sha = _run_cmd(["git", "--no-optional-locks", "rev-parse", "--short", "HEAD"], cwd=repo_root)
    if staged_lines:
        _run_cmd(["git", "--no-optional-locks", "commit", "-m", commit_message], cwd=repo_root)
        sha = _run_cmd(["git", "--no-optional-locks", "rev-parse", "--short", "HEAD"], cwd=repo_root)

    result: dict = {"commit": sha, "pushed": False, "about_updated": False, "live_verified": False}
    if no_push:
        return result

    _run_cmd(["git", "--no-optional-locks", "branch", "-f", "master", "main"], cwd=repo_root)
    _run_cmd(
        ["git", "--no-optional-locks", "push", "--atomic", "origin", "HEAD:refs/heads/main", "HEAD:refs/heads/master"],
        cwd=repo_root,
    )
    result["pushed"] = True

    if not skip_about and shutil.which("gh"):
        about_desc = (
            f"{total_games} Korean browser games for kids and families · "
            "Learning, puzzles, 3D games and local two-player racing"
        )
        _run_cmd(["gh", "repo", "edit", GITHUB_REPO, "--description", about_desc], cwd=repo_root)
        result["about_updated"] = True

    if not skip_live:
        _run_cmd([sys.executable, "-B", "scripts/verify_integrity.py", "--live"], cwd=repo_root, timeout=180)
        for suffix in (f"{slug}/index.html", f"{slug}/thumb.svg"):
            url = f"{PAGES_BASE_URL}/{suffix}"
            with urllib.request.urlopen(url, timeout=20) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"Live URL returned {resp.status}: {url}")
        result["live_verified"] = True

    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="jangyoon-s-game 종단 제작·검증·GitHub Pages 발행 파이프라인")
    parser.add_argument("--repo-root", type=Path, default=DEFAULT_REPO_ROOT, help="대상 jangyoon-s-game 저장소 경로")
    parser.add_argument("--slug", required=True, help="게임 폴더명/ID (예: mole-royale-3d)")
    parser.add_argument("--title", required=True, help="영문/대표 타이틀")
    parser.add_argument("--title-ko", required=True, help="한국어 타이틀")
    parser.add_argument("--description", required=True, help="한국어 설명 (한글 필수)")
    parser.add_argument("--category", default="3D 아케이드", help="카테고리 라벨")
    parser.add_argument("--menu-group", default="", help="menu.json 그룹 ID (기본: 3d 또는 kids)")
    parser.add_argument("--collections", nargs="*", default=["family"], help="collections 배열")
    parser.add_argument("--no-spotlight", action="store_true", help="spotlight=false 지정")
    parser.add_argument("--created", default="", help="등록일 YYYY-MM-DD (기본: 오늘)")
    parser.add_argument("--source-zip", type=Path, default=None, help="AI Studio 등 소스 ZIP 경로")
    parser.add_argument("--source-dir", type=Path, default=None, help="로컬 소스 폴더 경로")
    parser.add_argument("--source-html", type=Path, default=None, help="단일 HTML 파일 경로")
    parser.add_argument("--thumb", type=Path, default=None, help="기존 thumb.svg 직접 지정 경로")
    parser.add_argument("--badge", default="", help="자동 생성 썸네일 배지 텍스트 (기본: --category)")
    parser.add_argument("--start-button", default="", help="Playwright 스크린샷 전 클릭할 시작 버튼명")
    parser.add_argument("--scratch", type=Path, default=Path(r"D:\workspace\runtime\tmp"), help="로컬 SSD 격리 임시 루트")
    parser.add_argument("--message", "-m", default="", help="커밋 메시지")
    parser.add_argument("--skip-lint", action="store_true", help="npm/bun lint 단계 건너뛰기")
    parser.add_argument("--skip-playwright", action="store_true", help="로컬 Playwright QA 건너뛰기")
    parser.add_argument("--skip-visual-gate", action="store_true", help="verify_game_visuals.py 하드 게이트 건너뛰기")
    parser.add_argument("--regen-thumb", action="store_true", help="기존 thumb.svg가 있어도 재생성")
    parser.add_argument("--dry-run", action="store_true", help="빌드·QA·동기화·검증까지만 수행 (커밋·푸시 생략)")
    parser.add_argument("--no-push", action="store_true", help="커밋까지만 수행")
    parser.add_argument("--skip-about", action="store_true", help="GitHub repo About 갱신 생략")
    parser.add_argument("--skip-live", action="store_true", help="--live 실서버 HTTP 확인 생략")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    repo_root = args.repo_root.resolve(strict=True)
    slug = validate_slug(args.slug)
    validate_korean_description(args.description)

    summary: dict = {"slug": slug, "repo_root": str(repo_root)}
    summary["build"] = build_source_to_folder(
        repo_root,
        slug,
        source_zip=args.source_zip,
        source_dir=args.source_dir,
        source_html=args.source_html,
        scratch_root=args.scratch,
        skip_lint=args.skip_lint,
    )

    thumb_dest = repo_root / slug / "thumb.svg"
    if args.thumb is not None:
        shutil.copy2(args.thumb.resolve(strict=True), thumb_dest)
        ET.parse(str(thumb_dest))

    screenshot_path = args.scratch / f"jangyoon-pipe-{slug}" / "thumb-capture.png"
    if args.source_dir is not None and not args.skip_visual_gate:
        vg = run_visual_hard_gate(args.source_dir.resolve(strict=True))
        summary["visual_hard_gate"] = "PASS" if vg is not None else "SKIPPED_NO_QA_OUT"

    if not args.skip_playwright:
        summary["playwright_qa"] = run_playwright_qa(
            repo_root,
            slug,
            start_button_text=args.start_button,
            screenshot_out=screenshot_path,
        )

    if args.thumb is None and (not thumb_dest.exists() or args.regen_thumb):
        if not screenshot_path.is_file():
            raise RuntimeError("Cannot generate thumb.svg without --thumb or Playwright screenshot.")
        thumb_bytes = generate_thumb_svg(
            screenshot_path,
            thumb_dest,
            badge=args.badge or args.category,
            title_ko=args.title_ko,
        )
        summary["thumb_bytes"] = thumb_bytes

    total_games = register_catalog_entries(
        repo_root,
        slug=slug,
        title=args.title,
        title_ko=args.title_ko,
        description=args.description,
        category=args.category,
        menu_group=args.menu_group,
        collections=args.collections,
        spotlight=not args.no_spotlight,
        created=args.created,
    )
    summary["total_games"] = total_games

    _run_cmd([sys.executable, "-B", "scripts/sync_metadata.py"], cwd=repo_root, timeout=180)
    summary["sync_and_local_gates"] = "PASS"

    if args.dry_run:
        summary["dry_run"] = True
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    commit_msg = args.message.strip() or f"feat(game): add {slug} ({args.title_ko}) with 7-point sync"
    summary["publish"] = commit_and_push(
        repo_root,
        slug,
        commit_msg,
        total_games,
        no_push=args.no_push,
        skip_about=args.skip_about,
        skip_live=args.skip_live,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
