import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import normalize as n


class NormalizeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.films = root / "Films"
        self.films.mkdir()
        (root / "state").mkdir()
        for change in (patch.multiple(b, ROOT=root, STATE=root / "state"), patch.object(n, "ROOT", self.films)):
            change.start()
            self.addCleanup(change.stop)
        self.folder = self.films / "ancien"
        self.folder.mkdir()
        self.src = self.folder / "abc.mkv"
        self.src.write_bytes(b"movie")
        self.item = dict(Id="1", ProviderIds={"Tmdb":"123"}, Name="Film", ProductionYear=2000, MediaSources=[{}])
        self.index = {str(self.src):(self.item,"")}

    def test_roundtrip(self):
        (self.folder / "trailers").mkdir()
        (self.folder / "trailers" / "preview.mp4").write_bytes(b"preview")
        (self.folder / "logo.png").touch()
        self.src.with_suffix(".fr.srt").touch()
        rows = n.plan(self.index)
        job = b.execute(rows, [])
        self.folder.rmdir()
        dest = self.films / "Film (2000) [tmdbid-123]"
        self.assertTrue((dest / "Film (2000).fr.srt").exists())
        self.assertTrue((dest / "logo.png").exists())
        b.restore(job)
        self.assertEqual(self.src.read_bytes(), b"movie")
        self.assertEqual((self.folder / "trailers" / "preview.mp4").read_bytes(), b"preview")

    def test_versions_untouched(self):
        second = self.films / "hd.mkv"
        second.write_bytes(b"version")
        self.index[str(second)] = (dict(self.item, Id="2"), "")
        self.assertEqual(n.plan(self.index), [])
