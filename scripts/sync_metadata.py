#!/usr/bin/env python3
"""
장윤이 게임 아케이드 (jangyoon-s-game) — 7대 메타데이터 원자적 자동 동기화기 (sync_metadata.py)

역할:
1. games.json을 단일 진실 공급원(SSOT)으로 삼아 전체 게임 목록 및 개수 파악
2. 7대 필수 문서/에셋을 원자적으로 자동 갱신:
   - menu.json (최신 게임 메뉴 카테고리 누락 방지 자동 추가)
   - README.md (배지, 상단 설명, 히어로 링크, 서머리 카운터, 전체 게임 목록 표, 최근 변경사항 헤더/카운터)
   - docs/github-about.md (카운터 동기화)
   - index.html (메타 설명 카운터 동기화)
   - docs/assets/portfolio-hero.svg (SVG 텍스트 카운터 동기화)
   - CHANGES.md (최신 총 게임 카운터 동기화)
3. 갱신 후 verify_integrity.py를 자동 실행하여 무결성 100% PASS 검증
"""

import os
import sys
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from verify_integrity import recent_games, catalog_content_errors

REPO_ROOT = Path(__file__).resolve().parent.parent
GAMES_JSON = REPO_ROOT / "games.json"
MENU_JSON = REPO_ROOT / "menu.json"
README_MD = REPO_ROOT / "README.md"
CATALOG_MD = REPO_ROOT / "CATALOG.md"
STATUS_MD = REPO_ROOT / "STATUS.md"
INDEX_HTML = REPO_ROOT / "index.html"
SITEMAP_XML = REPO_ROOT / "sitemap.xml"
LLMS_TXT = REPO_ROOT / "llms.txt"
LLMS_FULL_TXT = REPO_ROOT / "llms-full.txt"
GITHUB_ABOUT = REPO_ROOT / "docs" / "github-about.md"
HERO_SVG = REPO_ROOT / "docs" / "assets" / "portfolio-hero.svg"
CHANGES_MD = REPO_ROOT / "CHANGES.md"
VERIFY_SCRIPT = REPO_ROOT / "scripts" / "verify_integrity.py"
PAGES_BASE_URL = "https://shinjaehyun20.github.io/jangyoon-s-game"

def sync_all():
    print("=" * 60)
    print(" 🔄 장윤이 게임 아케이드 7대 메타데이터 원자적 자동 동기화")
    print("=" * 60)

    if not GAMES_JSON.exists():
        print(f"[ERROR] games.json이 존재하지 않습니다: {GAMES_JSON}")
        return False

    with open(GAMES_JSON, "r", encoding="utf-8") as f:
        games = json.load(f)

    errors = catalog_content_errors(games)
    if errors:
        for error in errors:
            print(f"[ERROR] {error}")
        return False

    total_games = len(games)
    count_str = str(total_games)
    print(f"[*] 총 등록 게임 수: {total_games}개")

    today_str = datetime.now().strftime("%Y-%m-%d")
    year_month = datetime.now().strftime("%Y-%m")

    # 0. games.json 최신 상위 게임 'created' 필드 자동 보완
    games_modified = False
    for g in games[:5]:
        if not g.get("created"):
            g["created"] = today_str
            games_modified = True
            print(f"[*] games.json 'created' 필드 자동 보완: {g.get('id')} -> {today_str}")

    if games_modified:
        with open(GAMES_JSON, "w", encoding="utf-8") as f:
            json.dump(games, f, ensure_ascii=False, indent=2)
        print("[OK] games.json 'created' 필드 자동 갱신 완료")

    latest_games = recent_games(games)

    # 1. menu.json 동기화
    if MENU_JSON.exists():
        try:
            with open(MENU_JSON, "r", encoding="utf-8") as f:
                menu = json.load(f)
            
            existing_menu_ids = set()
            kids_cat = None
            if isinstance(menu, list):
                for cat in menu:
                    if isinstance(cat, dict):
                        if cat.get("id") == "kids":
                            kids_cat = cat
                        for item in cat.get("items", []):
                            if isinstance(item, dict) and "id" in item:
                                existing_menu_ids.add(item["id"])

            added = False
            if kids_cat is not None and "items" in kids_cat:
                for g in latest_games:
                    gid = g.get("id")
                    if gid and gid not in existing_menu_ids:
                        kids_cat["items"].insert(0, {
                            "id": gid,
                            "title": g.get("title_ko", g.get("title", gid)),
                            "path": f"{gid}/index.html"
                        })
                        print(f"[*] menu.json 'kids'에 신규 게임 추가: {gid}")
                        added = True
            
            if added:
                with open(MENU_JSON, "w", encoding="utf-8") as f:
                    json.dump(menu, f, ensure_ascii=False, indent=2)
                print("[OK] menu.json 동기화 완료")
            else:
                print("[*] menu.json 최신 게임 이미 반영됨")
        except Exception as e:
            print(f"[WARN] menu.json 동기화 중 예외: {e}")

    # 2. README.md 경량 쇼케이스 동기화 (< 25KB 유지, 전체 표는 CATALOG.md 분리)
    if README_MD.exists():
        readme = README_MD.read_text(encoding="utf-8")

        # 배지·상단·영문·링크 카운터 동기화
        readme = re.sub(r'badge/games-\d+-6C5CE7', f'badge/games-{count_str}-6C5CE7', readme)
        readme = re.sub(r'어린이 미니게임 \d+개', f'어린이 미니게임 {count_str}개', readme)
        readme = re.sub(r'\b\d+ Zero-Install Browser Games', f'{count_str} Zero-Install Browser Games', readme)
        readme = re.sub(r'\b\d+개의 게임을', f'{count_str}개의 게임을', readme)
        readme = re.sub(r'전체 \d+개 게임 목록', f'전체 {count_str}개 게임 목록', readme)
        readme = re.sub(r'전체 \d+개 목록', f'전체 {count_str}개 목록', readme)

        # 최근 변경사항 섹션 처리
        rc_header = f"## 최근 변경사항 ({year_month})"
        if rc_header not in readme:
            readme = re.sub(r'(## 최근 변경사항 \(\d{4}-\d{2}\))', f'{rc_header}\n\n\\1', readme, count=1)

        rc_match = re.search(r'## 최근 변경사항 \(\d{4}-\d{2}\)(.*?)(?=\n---|\n## |\Z)', readme, re.DOTALL)
        if rc_match:
            rc_content = rc_match.group(1)
            missing_in_rc = False
            for g in latest_games:
                gid = g.get("id", "")
                t_ko = g.get("title_ko", "")
                if gid not in rc_content and t_ko not in rc_content:
                    missing_in_rc = True
                    break

            if missing_in_rc:
                game_links = ", ".join(f"[{g.get('title_ko', g.get('title'))}]({g.get('id')}/index.html)" for g in latest_games)
                new_line = f"\n- {today_str}: {game_links} (총 {count_str}개)\n"
                updated_rc = new_line + rc_content
            else:
                updated_rc = re.sub(r'\(총 \d+개\)', f'(총 {count_str}개)', rc_content, count=1)

            # 모바일 가독성을 위해 최근 변경사항은 최신 8줄만 README에 유지
            rc_lines = [ln for ln in updated_rc.splitlines() if ln.strip().startswith("- ")]
            compact_rc = "\n" + "\n".join(rc_lines[:8]) + "\n"
            readme = readme[:rc_match.start(1)] + compact_rc + readme[rc_match.end(1):]

        README_MD.write_text(readme, encoding="utf-8")
        print(f"[OK] README.md 경량 카운터·변경사항 동기화 완료 ({len(readme.encode('utf-8'))} bytes)")

    # 2b. CATALOG.md 전체 게임 도감 (games.json 역순 1:1 생성)
    cat_lines = [
        f"# 📚 장윤이 게임 놀이터 전체 도감 ({count_str}개)\n\n",
        f"> [← README로 돌아가기](README.md) · [🚀 지금 바로 플레이]({PAGES_BASE_URL}/)\n\n",
        f"총 **{count_str}개**의 무료 브라우저 미니게임 전체 목록입니다.\n\n",
        "| # | 게임 | 설명 | 카테고리 | 바로 실행 |\n",
        "|---:|---|---|---|---|\n",
    ]
    for idx, g in enumerate(reversed(games), 1):
        t_ko = g.get("title_ko", g.get("title", "")).replace("|", "/")
        gid = g.get("id", "")
        path = g.get("path", "")
        desc = g.get("description", "").replace("|", "/")
        cat = (g.get("category") if g.get("spotlight") else "어린이/아케이드") or "어린이/아케이드"
        cat_lines.append(
            f"| {idx} | [{t_ko} (`{gid}`)](./{path}) | {desc} | {cat} | [플레이]({PAGES_BASE_URL}/{gid}/) |\n"
        )
    CATALOG_MD.write_text("".join(cat_lines), encoding="utf-8")
    print(f"[OK] CATALOG.md 전체 {count_str}개 도감 동기화 완료")

    # 2c. STATUS.md 동기화
    if STATUS_MD.exists():
        status_txt = STATUS_MD.read_text(encoding="utf-8")
        status_txt = re.sub(r'총 \d+개 게임', f'총 {count_str}개 게임', status_txt)
        STATUS_MD.write_text(status_txt, encoding="utf-8")
        print(f"[OK] STATUS.md 카운터 동기화 완료 ({count_str}개)")

    # 3. docs/github-about.md
    if GITHUB_ABOUT.exists():
        about = GITHUB_ABOUT.read_text(encoding="utf-8")
        about = re.sub(r'\d+개 어린이', f'{count_str}개 어린이', about)
        about = re.sub(r'244개|246개', f'{count_str}개', about)
        GITHUB_ABOUT.write_text(about, encoding="utf-8")
        print(f"[OK] docs/github-about.md 카운터 동기화 완료 ({count_str}개)")

    # 4. index.html (meta description, OG/Twitter, JSON-LD)
    if INDEX_HTML.exists():
        html = INDEX_HTML.read_text(encoding="utf-8")
        html = re.sub(r'총 \d+개의', f'총 {count_str}개의', html)
        html = re.sub(r'\d+개 무료 브라우저', f'{count_str}개 무료 브라우저', html)
        html = re.sub(r'미니게임 \d+개', f'미니게임 {count_str}개', html)
        html = re.sub(r'\d+개 모든 게임', f'{count_str}개 모든 게임', html)
        html = re.sub(r'총 \d+종을', f'총 {count_str}종을', html)
        html = re.sub(r'"numberOfItems":\s*\d+', f'"numberOfItems": {count_str}', html)
        INDEX_HTML.write_text(html, encoding="utf-8")
        print(f"[OK] index.html 메타·SEO·AEO 카운터 동기화 완료 ({count_str}개)")

    # 4b. sitemap.xml (검색엔진 유입용 루트 + 전체 게임 URL)
    sm_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>\n',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n',
        f'  <url><loc>{PAGES_BASE_URL}/</loc><priority>1.0</priority></url>\n',
    ]
    for g in games:
        gid = g.get("id", "")
        if gid:
            sm_lines.append(f'  <url><loc>{PAGES_BASE_URL}/{gid}/</loc><priority>0.8</priority></url>\n')
    sm_lines.append('</urlset>\n')
    SITEMAP_XML.write_text("".join(sm_lines), encoding="utf-8")
    print(f"[OK] sitemap.xml 동기화 완료 ({len(games) + 1} URLs)")

    # 4c. llms.txt & llms-full.txt (GEO AI 검색엔진 추천용 구조화 인덱스)
    by_id = {g.get("id"): g for g in games if g.get("id")}
    featured_ids = [
        "solar-coast-gp-3d",
        "mole-royale-3d",
        "neon-brick-breaker-3d",
        "starweave",
        "apex-drive",
        "jangyoon-cloud-island-3d",
        "monster-park",
        "moon-rocket-math",
    ]
    featured_lines = []
    for fid in featured_ids:
        fg = by_id.get(fid)
        if fg:
            featured_lines.append(
                f"- [{fg.get('title_ko', fg.get('title', fid))} ({fg.get('title', fid)})]({PAGES_BASE_URL}/{fid}/): {fg.get('description', '')}\n"
            )
    llms_txt = "".join([
        f"# 장윤이 게임 놀이터 · Jangyoon's Game Arcade\n\n",
        f"> Zero-install, mobile-first collection of {count_str} free browser mini-games (3D Three.js racing/defense, 2-player local co-op, and Korean kids' math/Hangul learning games).\n\n",
        f"- Live Arcade Hub: {PAGES_BASE_URL}/\n",
        f"- GitHub Repository: https://github.com/shinjaehyun20/jangyoon-s-game\n",
        f"- Full Catalog ({count_str} games): https://github.com/shinjaehyun20/jangyoon-s-game/blob/main/CATALOG.md\n",
        f"- Machine Index ({count_str} games): {PAGES_BASE_URL}/llms-full.txt\n",
        f"- Sitemap ({len(games) + 1} URLs): {PAGES_BASE_URL}/sitemap.xml\n\n",
        "## Featured 3D & Kids Games\n",
        *featured_lines,
        "\n## Category Entry Points\n",
        f"- [3D Games]({PAGES_BASE_URL}/?group=3d): WebGL & Blender 3D racing, tower defense, and arcade titles\n",
        f"- [2-Player Family Games]({PAGES_BASE_URL}/?group=family): Split-screen racing and keyboard co-op mini-games\n",
        f"- [Full {count_str}-Game Hub]({PAGES_BASE_URL}/): All instant-play Korean kids' learning, puzzle, and creative tools\n",
    ])
    LLMS_TXT.write_text(llms_txt, encoding="utf-8")

    llms_full_lines = [
        f"# Jangyoon's Game Arcade — Complete {count_str}-Game Index\n",
        f"> Root Hub: {PAGES_BASE_URL}/\n\n",
    ]
    for idx, g in enumerate(reversed(games), 1):
        gid = g.get("id", "")
        t_ko = g.get("title_ko", g.get("title", gid))
        t_en = g.get("title", gid)
        cat = (g.get("category") if g.get("spotlight") else "어린이/아케이드") or "어린이/아케이드"
        desc = g.get("description", "")
        llms_full_lines.append(f"{idx}. {t_ko} ({t_en}) [{cat}] — {PAGES_BASE_URL}/{gid}/ : {desc}\n")
    LLMS_FULL_TXT.write_text("".join(llms_full_lines), encoding="utf-8")
    print(f"[OK] llms.txt & llms-full.txt GEO 인덱스 동기화 완료 ({count_str}개)")

    # 5. docs/assets/portfolio-hero.svg (상단 'N개의 작은 모험' 포함 3곳 모두 동기화)
    if HERO_SVG.exists():
        hero = HERO_SVG.read_text(encoding="utf-8")
        hero = re.sub(r'>\d+</text>', f'>{count_str}</text>', hero)
        hero = re.sub(r'\d+개 어린이용', f'{count_str}개 어린이용', hero)
        hero = re.sub(r'\d+개의 작은 모험', f'{count_str}개의 작은 모험', hero)
        HERO_SVG.write_text(hero, encoding="utf-8")
        print(f"[OK] docs/assets/portfolio-hero.svg 3개 카운터 동기화 완료 ({count_str}개)")

    # 6. CHANGES.md
    if CHANGES_MD.exists():
        changes = CHANGES_MD.read_text(encoding="utf-8")
        if f"(총 {count_str}개)" not in changes and f"총 {count_str}개" not in changes:
            changes = re.sub(r'\(총 \d+개\)', f'(총 {count_str}개)', changes, count=1)
            CHANGES_MD.write_text(changes, encoding="utf-8")
            print(f"[OK] CHANGES.md 카운터 동기화 완료 ({count_str}개)")
        else:
            print("[*] CHANGES.md 이미 최신 카운터 반영됨")

    print("\n" + "=" * 60)
    print(" 🧪 유닛테스트(test_*.py) 자동 실행")
    print("=" * 60)
    test_res = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(REPO_ROOT / "scripts"), "-p", "test_*.py"], cwd=REPO_ROOT)
    if test_res.returncode != 0:
        print("\n❌ [FAIL] 유닛테스트 실패. 테스트 케이스를 점검하세요.")
        return False

    print("\n" + "=" * 60)
    print(" 🧪 무결성 검증기(verify_integrity.py) 자동 실행")
    print("=" * 60)
    res = subprocess.run([sys.executable, str(VERIFY_SCRIPT), "--skip-live"], cwd=REPO_ROOT)
    if res.returncode == 0:
        print("\n🎉 [SUCCESS] 7대 메타데이터 동기화 및 무결성 검증 100% 통과 (PASS)!")
        return True
    else:
        print("\n❌ [FAIL] 무결성 검증 실패. 에러 로그를 확인하세요.")
        return False

if __name__ == "__main__":
    success = sync_all()
    sys.exit(0 if success else 1)
