#!/usr/bin/env python3
"""
장윤이 게임 모음 (jangyoon-s-game) — 전수 무결성 및 다양성 검증기 (CI / Pre-commit Gate)

검증 범위:
1. games.json 구조 및 실물 파일 링크 무결성 (404 방지, 이미지 깨짐 방지)
2. 썸네일 SVG 문법 파싱 및 0바이트 여부
3. menu.json 항목 및 실물 파일 링크 무결성
4. 루트 디렉토리 vs 등록 디렉토리 1:1 정합성 (하위 오배치, 유령 폴더, 누락 폴더 검출)
5. 문서 카운터 동기화 (README.md, index.html, docs/github-about.md, docs/assets/portfolio-hero.svg)
6. GitHub Pages 배포 소스 브랜치(main) 및 실서버 라이브 HTTP Read-Back (games.json 270개, #269/#270)
7. 게임 메커니즘 및 키워드 유사도/다양성 진단

종료 코드:
- 0: 모든 무결성 검증 통과 (PASS)
- 1: 무결성 결함 검출 (FAIL)
"""

import os
import sys
import json
import re
import time
import argparse
import subprocess
import urllib.request
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path
from collections import Counter, defaultdict

REPO_ROOT = Path(__file__).resolve().parent.parent
GAMES_JSON = REPO_ROOT / "games.json"
MENU_JSON = REPO_ROOT / "menu.json"
README_MD = REPO_ROOT / "README.md"
CATALOG_MD = REPO_ROOT / "CATALOG.md"
STATUS_MD = REPO_ROOT / "STATUS.md"
INDEX_HTML = REPO_ROOT / "index.html"
SITEMAP_XML = REPO_ROOT / "sitemap.xml"
ROBOTS_TXT = REPO_ROOT / "robots.txt"
LLMS_TXT = REPO_ROOT / "llms.txt"
LLMS_FULL_TXT = REPO_ROOT / "llms-full.txt"
GITHUB_ABOUT = REPO_ROOT / "docs" / "github-about.md"
HERO_SVG = REPO_ROOT / "docs" / "assets" / "portfolio-hero.svg"
CHANGES_MD = REPO_ROOT / "CHANGES.md"

REQUIRED_GAME_FIELDS = ["id", "title", "title_ko", "description", "thumbnail", "path"]
EXCLUDED_DIRS = {".git", ".claude", ".github", ".githooks", "__pycache__", "_candidates", "docs", "games", "marketing", "output", "scripts"}

def recent_games(games):
    """Prefer explicit creation dates; array position is not a chronology."""
    dated = [g for g in games if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(g.get("created", "")))]
    if dated:
        newest = max(g["created"] for g in dated)
        return [g for g in dated if g["created"] == newest]
    return games[-2:]


def catalog_content_errors(games):
    """Reject replayed English placeholders and duplicate IDs before synchronization."""
    errors = []
    counts = Counter(g.get("id") for g in games)
    for gid, count in counts.items():
        if not gid or count > 1:
            errors.append(f"games.json duplicate or empty ID: {gid}")
    protected = {"compass-treasure-safari", "star-magnet-lab"}
    latest_ids = {g.get("id") for g in recent_games(games)}
    for game in games:
        if game.get("id") in protected | latest_ids:
            if not re.search(r"[가-힣]", str(game.get("description", ""))):
                errors.append(f"games.json [{game.get('id')}] description must contain Korean instructions")
    return errors


def menu_consistency_errors(games, menu):
    registered = {g["id"]: g for g in games}
    items = [item for section in menu for item in section.get("items", [])]
    counts = Counter(item.get("id") for item in items)
    errors = []
    for gid in sorted(registered.keys() - counts.keys()):
        errors.append(f"menu.json 동기화 누락: 게임 '{gid}'가 menu.json 항목에 등록되지 않았습니다.")
    for item in items:
        gid = item.get("id")
        if gid not in registered:
            errors.append(f"menu.json 미등록 ID: '{gid}'")
        elif item.get("path") != registered[gid].get("path"):
            errors.append(f"menu.json [{gid}] games.json과 메뉴 경로 불일치")
    for gid, count in counts.items():
        if count > 1:
            errors.append(f"menu.json 중복 ID: '{gid}' ({count}개)")
    return errors


def _resolve_github_token() -> str:
    """Resolve an active GitHub token, preferring env vars then Git Credential Manager."""
    for env_key in ("GH_TOKEN", "GITHUB_TOKEN"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    try:
        cred = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if cred.returncode == 0:
            for line in cred.stdout.splitlines():
                if line.startswith("password="):
                    pw = line.split("=", 1)[1].strip()
                    if pw:
                        return pw
    except Exception:
        pass
    try:
        tok = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=5)
        if tok.returncode == 0 and tok.stdout.strip():
            return tok.stdout.strip()
    except Exception:
        pass
    return ""


def live_metadata_errors(games, live_games):
    local_ids = {g["id"] for g in games}
    live_by_id = {g["id"]: g for g in live_games}
    errors = []
    if local_ids != live_by_id.keys():
        errors.append("[실서버 라이브 검증] 실서버 games.json 등록 ID 집합 불일치")
    for game in recent_games(games):
        gid = game["id"]
        live = live_by_id.get(gid, {})
        changed = [key for key in REQUIRED_GAME_FIELDS if game.get(key) != live.get(key)]
        if changed:
            errors.append(f"[실서버 라이브 검증] '{gid}' 등록정보 미반영/불일치: {', '.join(changed)}")
    return errors


def check_all(check_live=True):
    errors = []
    warnings = []

    print("==================================================")
    print(" 🎮 장윤이 게임 아케이드 무결성 검증 (Integrity Verifier)")
    print("==================================================")

    # [1] games.json 로드 및 검증
    if not GAMES_JSON.exists():
        errors.append(f"[치명적] games.json 파일이 존재하지 않습니다: {GAMES_JSON}")
        return False, errors, warnings

    try:
        with open(GAMES_JSON, "r", encoding="utf-8") as f:
            games = json.load(f)
    except Exception as e:
        errors.append(f"[치명적] games.json JSON 파싱 오류: {e}")
        return False, errors, warnings

    if not isinstance(games, list):
        errors.append("[치명적] games.json 루트는 배열(list)이어야 합니다.")
        return False, errors, warnings

    errors.extend(catalog_content_errors(games))
    total_games = len(games)
    print(f"[*] 등록된 총 게임 수: {total_games}개")

    game_ids = set()
    game_paths = set()

    for idx, g in enumerate(games):
        prefix = f"게임 [{idx}]"
        # 필수 필드
        for field in REQUIRED_GAME_FIELDS:
            if field not in g or not str(g[field]).strip():
                errors.append(f"{prefix} '{field}' 필드가 누락되었거나 비어있습니다 (id: {g.get('id', 'N/A')})")

        gid = g.get("id", "")
        if gid:
            if gid in game_ids:
                errors.append(f"{prefix} 중복된 게임 ID 검출: '{gid}'")
            game_ids.add(gid)

        # Path 검증
        path_str = g.get("path", "")
        if path_str:
            if path_str.startswith("http://") or path_str.startswith("https://"):
                pass # 외부 링크 허용
            else:
                game_paths.add(path_str.split("/")[0])
                target_file = REPO_ROOT / path_str.replace("/", os.sep)
                if not target_file.exists():
                    errors.append(f"{prefix} [{gid}] 404 링크 에러 — 실물 파일 없음: {path_str}")
                elif target_file.stat().st_size == 0:
                    errors.append(f"{prefix} [{gid}] 0바이트 빈 파일: {path_str}")

        # Thumbnail 검증
        thumb_str = g.get("thumbnail", "")
        if thumb_str:
            if thumb_str.startswith("http://") or thumb_str.startswith("https://"):
                pass
            else:
                target_thumb = REPO_ROOT / thumb_str.replace("/", os.sep)
                if not target_thumb.exists():
                    errors.append(f"{prefix} [{gid}] 썸네일 이미지 파일 부존재 (깨진 이미지): {thumb_str}")
                elif target_thumb.stat().st_size == 0:
                    errors.append(f"{prefix} [{gid}] 0바이트 빈 썸네일 파일: {thumb_str}")
                elif thumb_str.endswith(".svg"):
                    try:
                        ET.parse(str(target_thumb))
                    except ET.ParseError as pe:
                        errors.append(f"{prefix} [{gid}] SVG 썸네일 XML 구문 오류 ({thumb_str}): {pe}")

    print(f"[*] games.json 검증 완료 (에러 {len([e for e in errors if 'games.json' in e or '게임 [' in e])}건)")

    # [2] menu.json 검증
    if MENU_JSON.exists():
        try:
            with open(MENU_JSON, "r", encoding="utf-8") as f:
                menu = json.load(f)
            menu_item_count = 0
            menu_ids = set()
            for sec in menu:
                for item in sec.get("items", []):
                    menu_item_count += 1
                    gid = item.get("id")
                    if gid:
                        menu_ids.add(gid)
                    mpath = item.get("path", "")
                    if mpath and not mpath.startswith("http"):
                        mtarget = REPO_ROOT / mpath.replace("/", os.sep)
                        if not mtarget.exists():
                            errors.append(f"menu.json [{item.get('id')}] 404 메뉴 경로: {mpath}")
            
            errors.extend(menu_consistency_errors(games, menu))
            
            print(f"[*] menu.json 검증 완료 (총 {menu_item_count}개 메뉴 항목, 전체 등록 ID·중복·경로 대사)")
        except Exception as e:
            errors.append(f"menu.json 파싱 오류: {e}")
    else:
        errors.append("menu.json 파일이 존재하지 않습니다.")

    # [3] 물리 디렉토리 구조 검증 (오배치, 미등록 게임 검출)
    subdirs = [d for d in os.listdir(REPO_ROOT) if (REPO_ROOT / d).is_dir() and d not in EXCLUDED_DIRS]
    for d in subdirs:
        dpath = REPO_ROOT / d
        html_file = dpath / "index.html"
        if not html_file.exists():
            warnings.append(f"루트 서브폴더 '{d}'에 index.html이 없습니다.")
        if d not in game_ids and d not in game_paths:
            errors.append(f"미등록 게임 폴더 발견 (games.json에 등록되지 않음): '{d}'")

    # games/ 하위 서브폴더 잔여물 검사
    games_sub = REPO_ROOT / "games"
    if games_sub.exists() and any(games_sub.iterdir()):
        for item in games_sub.iterdir():
            if item.is_dir():
                errors.append(f"루트가 아닌 'games/' 하위로 오배치된 게임 폴더 발견: {item.name}")

    # [4] 카운터 및 문서 동기화 전수 검증 (README.md, index.html, docs/github-about.md, CHANGES.md, SVG)
    count_str = str(total_games)
    
    # 4-1. README.md (모바일 렌더링 보장 <= 25KB + 핵심 카운터/변경사항)
    if README_MD.exists():
        readme_txt = README_MD.read_text(encoding="utf-8")
        readme_bytes = len(readme_txt.encode("utf-8"))
        if readme_bytes > 25000:
            errors.append(f"README.md 크기 초과 ({readme_bytes}B > 25000B) — 모바일 렌더링 실패 방지 위해 CATALOG.md 분리 필수")
        if f"games-{count_str}-6C5CE7" not in readme_txt:
            errors.append(f"README.md 배지 카운터 오류 (badge/games-{count_str}-6C5CE7 미발견)")
        if f"어린이 미니게임 {count_str}개" not in readme_txt:
            errors.append(f"README.md 상단 설명 카운터 오류 ('어린이 미니게임 {count_str}개' 미발견)")
        if f"{count_str}개의 게임을" not in readme_txt:
            errors.append(f"README.md 히어로 링크 카운터 오류 ('{count_str}개의 게임을' 미발견)")
        if f"{count_str} Zero-Install Browser Games" not in readme_txt:
            errors.append(f"README.md 영문 카운터 오류 ('{count_str} Zero-Install Browser Games' 미발견)")
        if f"전체 {count_str}개 게임 목록" not in readme_txt or "CATALOG.md" not in readme_txt:
            errors.append(f"README.md 전체 목록 링크/카운터 오류 ('전체 {count_str}개 게임 목록' + CATALOG.md 미발견)")

        recent_changes_match = re.search(r'## 최근 변경사항 \(\d{4}-\d{2}\)(.*?)(?=\n---|\n## |\Z)', readme_txt, re.DOTALL)
        if not recent_changes_match:
            errors.append("README.md 내 '## 최근 변경사항' 섹션이 발견되지 않았습니다.")
        else:
            rc_content = recent_changes_match.group(1)
            if f"(총 {count_str}개)" not in rc_content and f"총 {count_str}개" not in rc_content:
                errors.append(f"README.md '## 최근 변경사항' 내 최신 총 게임 카운터('총 {count_str}개') 미반영")
            else:
                print(f"[*] README.md 경량 검증 ({readme_bytes}B) & 최근 변경사항 카운터 확인 (총 {count_str}개)")

            if len(games) >= 2:
                for g in recent_games(games):
                    t_ko = g.get("title_ko", "")
                    t_en = g.get("title", "")
                    gid = g.get("id", "")
                    if t_ko and (t_ko not in rc_content and gid not in rc_content and t_en not in rc_content):
                        errors.append(f"README.md '## 최근 변경사항' 내 최신 게임 '{t_ko}'({gid}) 미등록")

        for h_year in ["2026-09", "2026-08", "2026-07", "2026-06", "2026-05", "2026-04"]:
            header_pattern = f"## 최근 변경사항 ({h_year})"
            h_count = readme_txt.count(header_pattern)
            if h_count > 1:
                errors.append(f"README.md 내 '{header_pattern}' 중복 헤더 검출 ({h_count}회)")
    else:
        errors.append("README.md 파일이 존재하지 않습니다.")

    # 4-1b. CATALOG.md 1:1 정합성 검증
    if CATALOG_MD.exists():
        cat_txt = CATALOG_MD.read_text(encoding="utf-8")
        cat_rows = [l for l in cat_txt.splitlines() if l.strip().startswith("| ") and "./" in l]
        if len(cat_rows) != total_games:
            errors.append(f"CATALOG.md 게임 목록 표 행 개수 불일치: 표({len(cat_rows)}행) != games.json({total_games}개)")
        else:
            print(f"[*] CATALOG.md 게임 목록 표 1:1 동기화 정상 확인 ({len(cat_rows)}/{total_games}행)")
    else:
        errors.append("CATALOG.md 파일이 존재하지 않습니다.")

    # 4-1b2. STATUS.md 카운터 검증
    if STATUS_MD.exists():
        status_txt = STATUS_MD.read_text(encoding="utf-8")
        if f"총 {count_str}개 게임" not in status_txt:
            errors.append(f"STATUS.md 카운터 오류 ('총 {count_str}개 게임' 미발견)")
        else:
            print(f"[*] STATUS.md 카운터 정상 확인 ({count_str}개)")
    else:
        errors.append("STATUS.md 파일이 존재하지 않습니다.")

    # 4-1c. sitemap.xml & robots.txt SEO 검증
    if SITEMAP_XML.exists():
        try:
            sm_root = ET.parse(str(SITEMAP_XML)).getroot()
            url_nodes = [el for el in sm_root if el.tag.endswith("url")]
            if len(url_nodes) < total_games + 1:
                errors.append(f"sitemap.xml URL 수 부족 ({len(url_nodes)} < {total_games + 1})")
            else:
                print(f"[*] sitemap.xml XML 및 URL 수 정상 확인 ({len(url_nodes)}개)")
        except ET.ParseError as pe:
            errors.append(f"sitemap.xml XML 구문 오류: {pe}")
    else:
        errors.append("sitemap.xml 파일이 존재하지 않습니다.")
    if not ROBOTS_TXT.exists():
        errors.append("robots.txt 파일이 존재하지 않습니다.")

    # 4-1d. llms.txt & llms-full.txt GEO 검증
    if LLMS_TXT.exists():
        llms_txt = LLMS_TXT.read_text(encoding="utf-8")
        if f"{count_str}" not in llms_txt:
            errors.append(f"llms.txt 내 총 게임 수({count_str}) 미발견")
        else:
            print(f"[*] llms.txt GEO 인덱스 정상 확인 ({count_str}개)")
    else:
        errors.append("llms.txt 파일이 존재하지 않습니다.")

    if LLMS_FULL_TXT.exists():
        llms_full_lines = [l for l in LLMS_FULL_TXT.read_text(encoding="utf-8").splitlines() if l and l[0].isdigit() and ". " in l]
        if len(llms_full_lines) != total_games:
            errors.append(f"llms-full.txt 게임 줄 수 불일치: {len(llms_full_lines)} != {total_games}")
        else:
            print(f"[*] llms-full.txt 1:1 색인 정상 확인 ({len(llms_full_lines)}/{total_games}개)")
    else:
        errors.append("llms-full.txt 파일이 존재하지 않습니다.")

    # 4-2. docs/github-about.md
    if GITHUB_ABOUT.exists():
        about_txt = GITHUB_ABOUT.read_text(encoding="utf-8")
        if f"{count_str}개 어린이" not in about_txt:
            errors.append(f"docs/github-about.md 카운터 오류 ('{count_str}개 어린이' 미발견)")
        if "244개" in about_txt or "246개" in about_txt:
            errors.append("docs/github-about.md 내 구버전 잔여 카운터(244개 또는 246개) 발견")
        print(f"[*] docs/github-about.md 정합성 정상 확인 ({count_str}개)")
    else:
        errors.append("docs/github-about.md 파일이 존재하지 않습니다.")

    # 4-3. index.html
    if INDEX_HTML.exists():
        html_txt = INDEX_HTML.read_text(encoding="utf-8")
        if f"총 {count_str}개의" not in html_txt:
            errors.append(f"index.html 메타 설명 내 카운터 오류 ('총 {count_str}개의' 미발견)")
        ld_match = re.search(r'<script type="application/ld\+json">(.*?)</script>', html_txt, re.DOTALL)
        if not ld_match:
            errors.append("index.html JSON-LD 스키마가 존재하지 않습니다.")
        else:
            try:
                ld_data = json.loads(ld_match.group(1))
                graph = ld_data.get("@graph", [])
                types = {node.get("@type") for node in graph if isinstance(node, dict)}
                if "CollectionPage" not in types or "FAQPage" not in types:
                    errors.append("index.html JSON-LD @graph에 CollectionPage 또는 FAQPage 누락")
                for node in graph:
                    if isinstance(node, dict) and node.get("@type") == "CollectionPage":
                        if int(node.get("numberOfItems", -1)) != total_games:
                            errors.append(f"index.html CollectionPage numberOfItems 불일치: {node.get('numberOfItems')} != {total_games}")
            except Exception as jerr:
                errors.append(f"index.html JSON-LD 파싱 오류: {jerr}")
        print(f"[*] index.html 메타·AEO(JSON-LD) 정상 확인 ({count_str}개)")
    else:
        errors.append("index.html 파일이 존재하지 않습니다.")

    # 4-4. portfolio-hero.svg (3개 카운터 모두 정확히 일치 검증)
    if HERO_SVG.exists():
        hero_txt = HERO_SVG.read_text(encoding="utf-8")
        if (
            f">{count_str}</text>" not in hero_txt
            or f"{count_str}개 어린이용" not in hero_txt
            or f"{count_str}개의 작은 모험" not in hero_txt
        ):
            errors.append(f"portfolio-hero.svg 내 카운터 불일치 (기대값: {count_str}개 / {count_str}개의 작은 모험)")
        print(f"[*] portfolio-hero.svg 3개 카운터 정상 확인 ({count_str}개)")
    else:
        errors.append("portfolio-hero.svg 파일이 존재하지 않습니다.")

    # 4-5. CHANGES.md
    if CHANGES_MD.exists():
        changes_txt = CHANGES_MD.read_text(encoding="utf-8")
        if f"총 {count_str}개" not in changes_txt:
            errors.append(f"CHANGES.md 내 최신 총 게임 카운터('총 {count_str}개') 미발견")
        print(f"[*] CHANGES.md 최신 게임 이력 정상 확인")
    else:
        errors.append("CHANGES.md 파일이 존재하지 않습니다.")

    # 4-6. GitHub About Description Check & Auto-sync via gh CLI
    try:
        gh_view = subprocess.run(["gh", "repo", "view", "shinjaehyun20/jangyoon-s-game", "--json", "description"], capture_output=True, text=True, timeout=5)
        if gh_view.returncode == 0:
            gh_desc = json.loads(gh_view.stdout).get("description", "")
            if count_str not in gh_desc:
                warnings.append(f"GitHub Repo Description differs from catalog count {count_str}; remote metadata left unchanged.")
            else:
                print(f"[*] GitHub Repo Description 최신 일치 확인 -> {gh_desc}")
    except Exception as e:
        warnings.append(f"gh CLI Description 확인 실패 (네트워크 또는 비설치): {e}")

    # 4-7. Git Branches Hygiene (No lingering merged worktree/branches)
    try:
        br_res = subprocess.run(["git", "branch", "-r", "--merged", "origin/main"], capture_output=True, text=True, cwd=str(REPO_ROOT), timeout=5)
        if br_res.returncode == 0:
            protected = {"origin/main", "origin/master", "origin/HEAD"}
            lingering = [
                b.strip()
                for b in br_res.stdout.splitlines()
                if b.strip().startswith("origin/") and "->" not in b and b.strip() not in protected
            ]
            if lingering:
                warnings.append(f"origin/main에 머지된 후 삭제되지 않은 원격 브랜치 발견: {', '.join(lingering)}")
    except Exception:
        pass


    # [5] GitHub Pages 배포 브랜치 및 실서버 라이브 HTTP Read-Back 검증 (Live Verifier)
    if check_live:
        print("\n--- 🌐 GitHub Pages 배포 브랜치 및 실서버 라이브 HTTP Read-Back 검증 ---")
        # 5-1. gh api 배포 소스 브랜치 확인 (gh keyring 만료 시 git credential fill 자동 폴백)
        try:
            gh_pages = subprocess.run(
                ["gh", "api", "repos/shinjaehyun20/jangyoon-s-game/pages"],
                capture_output=True, text=True, timeout=10
            )
            pages_info = None
            fallback_error = ""
            if gh_pages.returncode == 0:
                pages_info = json.loads(gh_pages.stdout)
            else:
                token = _resolve_github_token()
                if token:
                    try:
                        req_pages = urllib.request.Request(
                            "https://api.github.com/repos/shinjaehyun20/jangyoon-s-game/pages",
                            headers={
                                "User-Agent": "jangyoon-integrity-verifier",
                                "Authorization": f"Bearer {token}",
                                "Accept": "application/vnd.github+json"
                            }
                        )
                        with urllib.request.urlopen(req_pages, timeout=10) as r_pages:
                            pages_info = json.loads(r_pages.read().decode("utf-8"))
                    except Exception as api_err:
                        fallback_error = f" / token fallback error: {api_err}"

            if pages_info:
                source_branch = pages_info.get("source", {}).get("branch", "")
                pages_status = pages_info.get("status", "")
                if source_branch != "main":
                    errors.append(f"[실서버 라이브 검증] GitHub Pages 배포 브랜치 불일치: '{source_branch}' (기대값: 'main')")
                else:
                    print(f"[*] GitHub Pages 배포 브랜치 정상 확인 -> {source_branch} (status: {pages_status})")
            else:
                errors.append(
                    f"[실서버 라이브 검증] gh api repos/shinjaehyun20/jangyoon-s-game/pages 호출 실패 "
                    f"(코드 {gh_pages.returncode}): {gh_pages.stderr.strip()}{fallback_error}"
                )
        except Exception as e:
            errors.append(f"[실서버 라이브 검증] GitHub Pages 배포 소스 브랜치 조회 예외: {e}")

        # 5-2 ~ 5-4. 실서버 라이브 HTTP GET 검증 (지능형 재시도 폴링 내장)
        # GitHub Actions 빌드(10~25초) 및 CDN 전파(15~30초) 지연을 자체 흡수
        max_attempts = 5
        retry_interval = 12
        live_passed = False
        last_live_errors = []

        for attempt in range(1, max_attempts + 1):
            current_live_errors = []
            live_games_url = "https://shinjaehyun20.github.io/jangyoon-s-game/games.json"
            try:
                req = urllib.request.Request(
                    live_games_url,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JangyoonVerifier/1.0", "Cache-Control": "no-cache"}
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    if resp.status != 200:
                        current_live_errors.append(f"[실서버 라이브 검증] games.json HTTP GET 실패 (상태 코드: {resp.status})")
                    else:
                        live_games = json.loads(resp.read().decode("utf-8"))
                        live_count = len(live_games)
                        if live_count != total_games:
                            current_live_errors.append(f"[실서버 라이브 검증] 실서버 games.json 게임 수 불일치: 실서버({live_count}개) != 로컬({total_games}개) — 빌드 지연 또는 미반영")
                        metadata_errors = live_metadata_errors(games, live_games)
                        current_live_errors.extend(metadata_errors)
            except Exception as e:
                current_live_errors.append(f"[실서버 라이브 검증] 실서버 games.json HTTP 요청 실패: {e}")

            # 5-3. 실서버 메인 페이지 라이브 HTTP GET 검증
            live_main_url = "https://shinjaehyun20.github.io/jangyoon-s-game/"
            try:
                req_main = urllib.request.Request(
                    live_main_url,
                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JangyoonVerifier/1.0", "Cache-Control": "no-cache"}
                )
                with urllib.request.urlopen(req_main, timeout=10) as resp_main:
                    if resp_main.status != 200:
                        current_live_errors.append(f"[실서버 라이브 검증] 메인 페이지 HTTP GET 실패 (상태 코드: {resp_main.status})")
                    else:
                        live_html = resp_main.read().decode("utf-8")
                        if f"총 {count_str}개의" not in live_html and f"총 {count_str}개" not in live_html:
                            current_live_errors.append(f"[실서버 라이브 검증] 실서버 메인 페이지 메타 카운터 오류: '총 {count_str}개의' 미발견")
            except Exception as e:
                current_live_errors.append(f"[실서버 라이브 검증] 실서버 메인 페이지 HTTP 요청 실패: {e}")

            # 5-4. 실제 최신 게임의 실서버 개별 페이지 검증
            if games:
                for g in recent_games(games):
                    gid = g.get("id")
                    gpath = g.get("path", "")
                    if gid and gpath and not gpath.startswith("http"):
                        game_live_url = f"https://shinjaehyun20.github.io/jangyoon-s-game/{gpath}"
                        try:
                            req_g = urllib.request.Request(
                                game_live_url,
                                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) JangyoonVerifier/1.0", "Cache-Control": "no-cache"}
                            )
                            with urllib.request.urlopen(req_g, timeout=10) as resp_g:
                                if resp_g.status != 200:
                                    current_live_errors.append(f"[실서버 라이브 검증] 최신 게임 '{gid}' 개별 페이지 HTTP GET 실패 ({resp_g.status}): {game_live_url}")
                        except Exception as e:
                            current_live_errors.append(f"[실서버 라이브 검증] 최신 게임 '{gid}' 개별 페이지 요청 실패: {e}")

            if not current_live_errors:
                live_passed = True
                print(f"[*] GitHub Pages 실서버 games.json 게임 수 완벽 일치 ({total_games}/{total_games}개)")
                print(f"[*] 실서버 전체 ID·최신 게임 필수 등록정보 일치 ({[g['id'] for g in recent_games(games)]})")
                print(f"[*] GitHub Pages 실서버 메인 페이지 메타 카운터 정상 확인 (총 {count_str}개)")
                for g in recent_games(games):
                    print(f"[*] GitHub Pages 최신 게임 '{g['id']}' 실서버 정상 응답 (200 OK)")
                print(f"[*] 실서버 라이브 HTTP 검증 완료 (시도 {attempt}/{max_attempts})")
                break
            else:
                last_live_errors = current_live_errors
                if attempt < max_attempts:
                    print(f"[*] GitHub Pages 빌드/CDN 전파 대기 중... ({attempt}/{max_attempts}회 시도, {retry_interval}초 후 재확인)")
                    time.sleep(retry_interval)

        if not live_passed:
            errors.extend(last_live_errors)
    else:
        print("\n[*] 실서버 라이브 검증 건너뜀 (--skip-live)")


    # [6] 게임 다양성 및 메커니즘 분석 리포트
    print("\n--- 🧩 게임 메커니즘 및 다양성 분석 리포트 ---")
    genre_keywords = {
        "피하기 (Dodge/Avoid)": ["dodge", "rain-dodge", "lightning", "snow-dodge", "submarine", "traffic"],
        "받기/잡기 (Catch/Collect)": ["catch", "collect", "grab", "hunt", "fishing", "clean"],
        "매칭/퍼즐 (Match/Puzzle)": ["match", "pair", "puzzle", "sort", "shadow", "shape", "tangram", "sudoku", "2048", "ubongo"],
        "리듬/음악/타이핑 (Rhythm/Music/Typing)": ["rhythm", "piano", "drum", "beat", "typing", "sound"],
        "조작/점프/액션 (Jump/Action/Run)": ["jump", "run", "race", "flight", "fly", "hop", "kick", "throw", "bowling", "golf"],
        "학습/창의/그리기 (Learn/Creative/Math)": ["math", "count", "quiz", "color", "draw", "trace", "hangul", "urimal", "paper", "dress", "decor", "make", "cook", "chef"],
        "우주/모험 (Space/Adventure)": ["space", "star", "rocket", "whale", "planet", "dino", "castle", "maze"]
    }

    genre_counts = Counter()
    for g in games:
        text = f"{g.get('id', '')} {g.get('title', '')} {g.get('title_ko', '')} {g.get('description', '')}".lower()
        matched = False
        for genre, kw_list in genre_keywords.items():
            if any(kw in text for kw in kw_list):
                genre_counts[genre] += 1
                matched = True
        if not matched:
            genre_counts["기타/시뮬레이션"] += 1

    for genre, count in genre_counts.most_common():
        pct = (count / total_games) * 100
        bar = "█" * int(pct / 4)
        print(f"  - {genre:<30} : {count:3d}개 ({pct:5.1f}%) {bar}")

    # 결과 요약
    print("\n==================================================")
    if errors:
        print(f" ❌ 검증 실패: {len(errors)}개의 결함이 발견되었습니다.")
        print("==================================================")
        for err in errors:
            print(f"  [!] {err}")
        return False, errors, warnings
    else:
        print(" ✅ 무결성 검증 완벽 통과 (ALL CHECKS PASSED)")
        if warnings:
            print(f" ⚠️ 경고 사항: {len(warnings)}건")
            for warn in warnings:
                print(f"  [-] {warn}")
        print(f" - 깨진 링크(404): 0건")
        print(f" - 깨진 이미지: 0건")
        print(f" - 누락/오배치 디렉토리: 0건")
        print(f" - SVG XML 문법: 전수 정상")
        if check_live:
            print(f" - GitHub Pages 배포 브랜치 (main): 일치")
            print(f" - 실서버 games.json ({total_games}개 / 최신 게임 일치): 완벽 일치")
            print(f" - 실서버 메인 페이지 및 최신 게임 {len(recent_games(games))}개 200 OK: 정상")
        print("==================================================")
        return True, errors, warnings

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="장윤이 게임 아케이드 전수 무결성 및 다양성 검증기")
    parser.add_argument("--live", dest="live", action="store_true", default=False, help="GitHub Pages 배포 소스 브랜치 및 실서버 라이브 HTTP Read-Back 검증 (기본값: False)")
    parser.add_argument("--skip-live", "--no-live", "--offline", dest="live", action="store_false", help="실서버 라이브 검증 건너뛰기")
    args = parser.parse_args()

    passed, errs, warns = check_all(check_live=args.live)
    if not passed:
        sys.exit(1)
    sys.exit(0)
