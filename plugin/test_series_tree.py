import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import series_tree as tree
import workflows as w


class TreeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        (root/"state").mkdir()
        for guard in (patch.multiple(b, ROOT=root, STATE=root/"state", idle=lambda:None, refresh=lambda j:"ok"),
                      patch.multiple(w,snapshot=lambda rows,*args:[dict(users={"u":{}},groups={}) for r in rows],
                                     capture=lambda rows:[{} for r in rows],accounts=lambda:["u"],
                                     restore_groups=lambda *a:None,restore_user=lambda *a:None)):
            guard.start()
            self.addCleanup(guard.stop)
        self.old=root/"Serie"/"Old"
        self.src=self.old/"Season 1"/"Old.S01E01.mkv"
        self.src.parent.mkdir(parents=True)
        self.src.write_bytes(b"movie")
        self.src.with_suffix(".fr.srt").write_bytes(b"sub")
        (self.old/"poster.jpg").touch()
        self.show=dict(id="id",name="Title",path=str(self.old),providers={"Tmdb":"123"},year=2004)
        self.ep=dict(Path=str(self.src),ParentIndexNumber=1,IndexNumber=1,ProviderIds={"Tvdb":"42"},Id="one")
        self.new=self.old.parent/"Title (2004) [tmdbid-123]"

    def test_roundtrip(self):
        group=tree.plan(self.show,[self.ep])
        job=tree.apply(group)
        dest=self.new/"Saison 01"/"Title - S01E01.mkv"
        self.assertEqual(dest.read_bytes(),b"movie")
        self.assertEqual(dest.with_suffix(".fr.srt").read_bytes(),b"sub")
        self.assertTrue((self.new/"poster.jpg").exists())
        from collections import defaultdict
        idx=defaultdict(list,{str(dest):[dict(self.ep,Id="new",SeriesId="newshow")]})
        with patch.object(w,"shows",return_value=[dict(self.show,id="newshow",path=str(self.new))]):
            w.finish(job,"verify",idx)
            w.finish(job,"undo",idx)
        self.assertEqual(self.src.read_bytes(),b"movie")
        self.assertTrue(self.src.with_suffix(".fr.srt").exists())

    def test_collision(self):
        self.new.mkdir()
        with self.assertRaises(RuntimeError):
            tree.plan(self.show,[self.ep])

    def test_missing_episode(self):
        self.src.with_name("Other.mkv").touch()
        with self.assertRaises(RuntimeError):
            tree.plan(self.show,[self.ep])

    def test_rollback_after_error(self):
        plan=tree.plan(self.show,[self.ep])
        original=tree.rename
        def fail(a,z,sig):
            if Path(a)==self.old:
                raise RuntimeError("interruption")
            original(a,z,sig)
        with patch.object(tree,"rename",side_effect=fail),self.assertRaises(RuntimeError):
            tree.apply(plan)
        self.assertTrue(self.src.exists())
        self.assertTrue(self.src.with_suffix(".fr.srt").exists())

    def test_previous_pending_blocks(self):
        with self.assertRaises(RuntimeError):
            tree.handle("treeRun",["a"*64],[dict(state="pending")])
