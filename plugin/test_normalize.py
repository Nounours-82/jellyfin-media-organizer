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

    def test_group_over_25(self):
        import films_batch as films
        from collections import defaultdict
        from contextlib import ExitStack
        import workflows as w
        for num in range(26):
            path = self.films/f"new{num}.mkv"
            path.write_bytes(b"movie")
            self.index[str(path)] = (dict(self.item, Id=str(num+2), Name=f"Title {num}",
                                          ProviderIds={"Tmdb":str(num+500)}),"")
        calls = []
        def api(path, method="GET"):
            calls.append((path, method))
            return [{"Locations":[str(self.films)],"ItemId":"films"}]
        def index(job):
            records = defaultdict(list)
            for row in job["rows"]:
                records[str(b.destination(row))].append(dict(Id=row["item"], ProviderIds=row["providers"]))
            return records
        with ExitStack() as stack:
            stack.enter_context(patch.multiple(b, catalog=lambda:self.index, idle=lambda:None, api=api))
            stack.enter_context(patch.multiple(w, snapshot=lambda rows:[dict(users={"u":{}},groups={}) for r in rows],
                capture=lambda rows:[{} for r in rows], accounts=lambda:["u"], lookup_index=index,
                restore_user=lambda *args:None, restore_groups=lambda *args:None))
            preview = b.handle("filmsPreview",[])
            self.assertEqual(len(preview["changes"]),27)
            self.assertTrue(self.src.exists())
            with self.assertRaises(RuntimeError):
                b.handle("filmsRun",["wrong"])
            result = b.handle("filmsRun",[preview["token"]])
            self.assertEqual(result["verified"],27)
            self.assertEqual(result["phase"],"finished")
            self.assertEqual(len(result["removed"]),1)
            self.assertEqual(calls.count(("/Items/films/Refresh?Recursive=true","POST")),1)
            self.assertEqual(b.handle("filmsStatus",[])["job"],result["job"])

    def test_conflicting_folder_reference(self):
        renamed=self.folder.rename(self.films/"Film (2000) [tmdbid-456]")
        excluded=[]
        self.assertEqual(n.plan({str(renamed/self.src.name):(self.item,"")},excluded),[])
        self.assertIn("Identifiant",excluded[0]["reason"])
