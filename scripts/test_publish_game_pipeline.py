"""Unit tests for publish_game_pipeline.py (pure Python stdlib)."""

import json
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import publish_game_pipeline as pipe  # noqa: E402


def _write_minimal_png(path: Path, width: int = 16, height: int = 9) -> None:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw_rows = b"".join(b"\x00" + (b"\x14\x28\x50" * width) for _ in range(height))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw_rows))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


class PublishGamePipelineTests(unittest.TestCase):
    def test_safe_extract_zip_blocks_zip_slip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            good_zip = root / "good.zip"
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr("index.html", "<h1>ok</h1>")
            sha, files = pipe.safe_extract_zip(good_zip, root / "out_good")
            self.assertEqual(64, len(sha))
            self.assertEqual(["index.html"], files)
            self.assertTrue((root / "out_good" / "index.html").is_file())

            bad_zip = root / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.txt", "evil")
            with self.assertRaises(ValueError):
                pipe.safe_extract_zip(bad_zip, root / "out_bad")

    def test_ensure_vite_relative_base_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            cfg = src / "vite.config.ts"
            cfg.write_text(
                "import {defineConfig} from 'vite';\nexport default defineConfig(() => {\n  return {\n    plugins: [],\n  };\n});\n",
                encoding="utf-8",
            )
            self.assertTrue(pipe.ensure_vite_relative_base(src))
            once = cfg.read_text(encoding="utf-8")
            self.assertIn("base: './'", once)
            self.assertFalse(pipe.ensure_vite_relative_base(src))
            self.assertEqual(once, cfg.read_text(encoding="utf-8"))

    def test_generate_thumb_svg_creates_valid_xml(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            png = root / "sample.png"
            _write_minimal_png(png)
            svg = root / "thumb.svg"
            size = pipe.generate_thumb_svg(png, svg, badge="3D 아케이드", title_ko="테스트 3D")
            self.assertGreater(size, 500)
            parsed = ET.parse(str(svg))
            self.assertEqual("{http://www.w3.org/2000/svg}svg", parsed.getroot().tag)
            txt = svg.read_text(encoding="utf-8")
            self.assertTrue("data:image/webp;base64," in txt or "data:image/png;base64," in txt)
            self.assertIn("테스트 3D", txt)

    def test_register_catalog_entries_updates_games_menu_changes_without_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "games.json").write_text(
                json.dumps([{"id": "old-game", "title": "Old", "title_ko": "옛게임", "description": "설명", "thumbnail": "old-game/thumb.svg", "path": "old-game/index.html"}], ensure_ascii=False),
                encoding="utf-8",
            )
            (repo / "menu.json").write_text(
                json.dumps(
                    [
                        {"id": "3d", "label": "3D 게임", "items": []},
                        {"id": "kids", "label": "어린이 추천", "items": [{"id": "old-game", "title": "옛게임", "path": "old-game/index.html"}]},
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (repo / "CHANGES.md").write_text("## 2026-12-14 — 이전 (총 1개)\n- 기존 항목\n", encoding="utf-8")

            total = pipe.register_catalog_entries(
                repo,
                slug="demo-3d-game",
                title="DEMO 3D",
                title_ko="데모 3D 게임",
                description="터치로 즐기는 데모 3D 게임입니다.",
                category="3D 아케이드",
                created="2026-12-16",
            )
            self.assertEqual(2, total)

            games = json.loads((repo / "games.json").read_text(encoding="utf-8"))
            self.assertEqual("demo-3d-game", games[0]["id"])
            menu = json.loads((repo / "menu.json").read_text(encoding="utf-8"))
            ids_3d = [x["id"] for x in menu[0]["items"]]
            ids_kids = [x["id"] for x in menu[1]["items"]]
            self.assertEqual(["demo-3d-game"], ids_3d)
            self.assertNotIn("demo-3d-game", ids_kids)
            changes = (repo / "CHANGES.md").read_text(encoding="utf-8")
            self.assertIn("## 2026-12-16 — 데모 3D 게임 (총 2개)", changes)
            self.assertIn("## 2026-12-14 — 이전 (총 1개)", changes)

            with self.assertRaises(ValueError):
                pipe.register_catalog_entries(
                    repo,
                    slug="bad-desc",
                    title="BAD",
                    title_ko="나쁜설명",
                    description="English only description",
                    category="3D 아케이드",
                )

    def test_run_visual_hard_gate_skips_when_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(pipe.run_visual_hard_gate(Path(tmp)))


if __name__ == "__main__":
    unittest.main()
