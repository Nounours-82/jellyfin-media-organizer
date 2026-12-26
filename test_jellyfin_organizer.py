import argparse
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jellyfin_organizer import build_dry_run_plan, cleanup_report, jellyfin_api_key


class ApiKeyTests(unittest.TestCase):
    def test_environment_precedes_file_and_file_is_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "api.env"
            config.write_text("JELLYFIN_API_KEY=file-key\n", encoding="utf-8")
            with patch.dict(os.environ, {"JELLYFIN_API_KEY": "plugin-key"}):
                self.assertEqual(jellyfin_api_key(str(config)), "plugin-key")
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(jellyfin_api_key(str(config)), "file-key")


class PlanTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_cleanup_review_only(self):
        films = self.root / "Films"
        films.mkdir()
        (films / "Movie.trickplay").mkdir()
        (films / "Old.trickplay").mkdir()
        (films / "Series").mkdir()
        for name in ["Movie.mkv", "Movie-backdrop2.jpg", "Old-logo.png", "Thumbs.db",
                     "Series/season01-poster.jpg", "Series/download.part", "Movie.trickplay/a.tmp"]:
            (films / name).touch()
        before = set(films.rglob("*"))
        result = cleanup_report(str(self.root), ["Films"])
        self.assertEqual({Path(i["path"]).name for i in result["review"]},
                         {"Old.trickplay", "Old-logo.png", "Thumbs.db", "download.part"})
        self.assertEqual(before, set(films.rglob("*")))
        self.assertTrue(cleanup_report(str(self.root), ["Missing"])["errors"])

    def test_duplicates_and_versions(self):
        films = self.root / "Films"
        nested = films / "Archives"
        nested.mkdir(parents=True)
        (films / "Film (2012) HD.mkv").write_bytes(b"abcd")
        (films / "Film (2012) UHD.mkv").write_bytes(b"dcba")
        (nested / "Copie.mp4").write_bytes(b"abcd")
        (films / "Vide.mp4").touch()
        (films / "Autre.mp4").touch()
        report = cleanup_report(str(self.root), ["Films"])
        self.assertEqual(report["videos_checked"], 3)
        self.assertEqual(len(report["duplicates"]), 1)
        self.assertEqual(len(report["versions"]), 1)
        self.assertEqual(report["potential_bytes"], 4)
        self.assertEqual((nested / "Copie.mp4").read_bytes(), b"abcd")

    def plan(self):
        library = {
            "path": str(self.root),
            "root_dirs": ["Film.trickplay", "Other.trickplay"],
            "root_files": [
                {"name": "Film.mkv", "kind": "video"},
                {"name": "Film-backdrop12.JPG", "kind": "asset"},
                {"name": "Film-logo2.mkv", "kind": "video"},
                {"name": "Film-logo2.png", "kind": "asset"},
            ],
        }
        return build_dry_run_plan(
            {"libraries": {"Films": library}}, argparse.Namespace(libraries=["Films"])
        )

    def test_exact_video_and_numbered_art(self):
        plan = self.plan()
        targets = {Path(m["source"]).name: Path(m["target_folder"]).name for m in plan["moves"]}
        self.assertEqual(targets["Film-backdrop12.JPG"], "Film")
        self.assertEqual(targets["Film-logo2.png"], "Film-logo2")
        self.assertEqual(targets["Film.trickplay"], "Film")
        self.assertEqual(plan["orphans"][0]["files"], ["Other.trickplay"])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_existing_trickplay_is_protected(self):
        (self.root / "Film" / "Film.trickplay").mkdir(parents=True)
        plan = self.plan()
        self.assertEqual(len(plan["collisions"]), 1)
        self.assertFalse(any(m["kind"] == "trickplay" for m in plan["moves"]))

    def test_file_blocking_folder(self):
        (self.root / "Film").touch()
        self.assertEqual(len(self.plan()["collisions"]), 3)
