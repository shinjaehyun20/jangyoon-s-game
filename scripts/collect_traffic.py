#!/usr/bin/env python3
"""
장윤이 게임 아케이드 (jangyoon-s-game) — GitHub 유입량·참조·트래픽 누적 수집기 (collect_traffic.py)

GitHub Traffic API는 최근 14일 데이터만 보관하므로, 일별 조회수(views)·클론(clones)·
유입 경로(referrers)·인기 경로(paths)·Star/Fork 스냅샷을 누적 JSON으로 병합 보관한다.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_REPO = "shinjaehyun20/jangyoon-s-game"
DEFAULT_OUT_DIR = Path(r"D:\workspace\runtime\tmp\jangyoon-traffic")


def _gh_api_json(endpoint: str) -> dict | list:
    proc = subprocess.run(
        ["gh", "api", endpoint],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh api {endpoint} failed ({proc.returncode}): {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def _gh_repo_stats(repo: str) -> dict:
    proc = subprocess.run(
        ["gh", "repo", "view", repo, "--json", "stargazerCount,forkCount,updatedAt,pushedAt"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh repo view failed ({proc.returncode}): {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def collect_snapshot(repo: str = DEFAULT_REPO, out_dir: Path = DEFAULT_OUT_DIR) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    history_path = out_dir / "traffic_history.json"
    report_path = out_dir / "traffic_report.md"

    existing = {}
    if history_path.is_file():
        try:
            existing = json.loads(history_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}

    repo_stats = _gh_repo_stats(repo)
    views_data = _gh_api_json(f"repos/{repo}/traffic/views")
    clones_data = _gh_api_json(f"repos/{repo}/traffic/clones")
    referrers = _gh_api_json(f"repos/{repo}/traffic/popular/referrers")
    paths = _gh_api_json(f"repos/{repo}/traffic/popular/paths")

    daily_views = dict(existing.get("daily_views", {}))
    for row in views_data.get("views", []):
        day = row["timestamp"][:10]
        daily_views[day] = {"count": row["count"], "uniques": row["uniques"]}

    daily_clones = dict(existing.get("daily_clones", {}))
    for row in clones_data.get("clones", []):
        day = row["timestamp"][:10]
        daily_clones[day] = {"count": row["count"], "uniques": row["uniques"]}

    now_iso = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    snapshots = list(existing.get("snapshots", []))
    snap = {
        "captured_at": now_iso,
        "stars": repo_stats.get("stargazerCount", 0),
        "forks": repo_stats.get("forkCount", 0),
        "views_14d": views_data.get("count", 0),
        "views_14d_uniques": views_data.get("uniques", 0),
        "clones_14d": clones_data.get("count", 0),
        "clones_14d_uniques": clones_data.get("uniques", 0),
        "referrers": referrers,
        "top_paths": paths,
    }
    snapshots.append(snap)

    history = {
        "repo": repo,
        "last_updated": now_iso,
        "latest": snap,
        "daily_views": dict(sorted(daily_views.items())),
        "daily_clones": dict(sorted(daily_clones.items())),
        "snapshots": snapshots[-60:],
    }
    history_path.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")

    ref_lines = [
        f"| `{r.get('referrer', '')}` | {r.get('count', 0)} | {r.get('uniques', 0)} |"
        for r in referrers
    ] or ["| *(수집된 참조 없음)* | 0 | 0 |"]

    path_lines = [
        f"| `{p.get('path', '')}` | {p.get('count', 0)} | {p.get('uniques', 0)} |"
        for p in paths
    ] or ["| *(수집된 경로 없음)* | 0 | 0 |"]

    view_days = sorted(history["daily_views"].items())[-14:]
    view_lines = [
        f"| {d} | {v['count']} | {v['uniques']} | {history['daily_clones'].get(d, {}).get('count', 0)} |"
        for d, v in view_days
    ]

    md = "\n".join([
        f"# 📈 `jangyoon-s-game` 유입·트래픽 누적 리포트",
        "",
        f"- **기록 시각**: {now_iso}",
        f"- **Stars / Forks**: ⭐ {snap['stars']} / 🍴 {snap['forks']}",
        f"- **최근 14일 조회(Views)**: **{snap['views_14d']}** (순방문자 {snap['views_14d_uniques']}명)",
        f"- **최근 14일 클론(Clones)**: **{snap['clones_14d']}** (순클론 {snap['clones_14d_uniques']}명)",
        f"- **누적 보존 일수**: 조회 {len(history['daily_views'])}일 · 클론 {len(history['daily_clones'])}일",
        "",
        "## 유입 경로 Top Referrers (14d)",
        "| 유입 출처 | 조회 수 | 순방문자 |",
        "|---|---:|---:|",
        *ref_lines,
        "",
        "## 인기 경로 Top Paths (14d)",
        "| 경로 | 조회 수 | 순방문자 |",
        "|---|---:|---:|",
        *path_lines,
        "",
        "## 일별 추이 (최근 14일)",
        "| 날짜 | 조회(Views) | 순방문자 | 클론(Clones) |",
        "|---|---:|---:|---:|",
        *view_lines,
        "",
    ])
    report_path.write_text(md, encoding="utf-8")
    return {
        "history_path": str(history_path),
        "report_path": str(report_path),
        "latest": snap,
        "preserved_days": len(history["daily_views"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="jangyoon-s-game GitHub 트래픽 누적 수집기")
    parser.add_argument("--repo", default=DEFAULT_REPO)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()
    res = collect_snapshot(args.repo, args.out_dir)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
