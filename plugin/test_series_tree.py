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

    def test_missing_and_changed_sidecars_do_not_block(self):
        self.src.with_suffix(".jpg").touch()
        job=tree.apply(tree.plan(self.show,[self.ep]))
        video=b.destination(job["rows"][0])
        video.with_suffix(".jpg").unlink()
        sub=video.with_suffix(".fr.srt")
        sub.write_bytes(b"edited")
        b.check_files(job)
        self.assertEqual(len(job["sidecarWarnings"]),2)
        self.assertEqual(sub.read_bytes(),b"edited")
        with self.assertRaises((RuntimeError,FileNotFoundError)):
            w.finish(job,"undo")
        video.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            b.check_files(job)
        video.unlink()
        with self.assertRaises(FileNotFoundError):
            b.check_files(job)

    def test_legacy_nfs_requires_original_series_and_video(self):
        job=tree.apply(tree.plan(self.show,[self.ep]))
        job.pop("storage",None)
        for _,sig in job["rows"][0]["files"]:
            sig[0]=999
        job["tree"][-1][2][0]=999
        with patch.object(b,"nfs_mount",return_value=None),self.assertRaises(RuntimeError):
            b.check_files(job)
        with patch.object(b,"nfs_mount",return_value=["nas","/",1]):
            b.check_files(job)
            self.assertEqual(job["sidecarWarnings"],[])
            job["tree"][-1][2][1]+=1
            with self.assertRaises(RuntimeError):
                b.check_files(job)
            job["storage"]=["other","/",1]
            with self.assertRaises(RuntimeError):
                b.check_files(job)
            job["storage"]=["nas","/",1]
            b.check_files(job)
            b.destination(job["rows"][0]).write_bytes(b"replaced")
            with self.assertRaises(RuntimeError):
                b.check_files(job)

    def test_sidecar_symlink_still_blocked(self):
        job=tree.apply(tree.plan(self.show,[self.ep]))
        video=b.destination(job["rows"][0])
        sub=video.with_suffix(".fr.srt")
        sub.unlink()
        sub.symlink_to(video)
        with self.assertRaises(RuntimeError):
            b.check_files(job)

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

    def test_verify_every_pending_tree(self):
        from collections import defaultdict
        job=tree.apply(tree.plan(self.show,[self.ep]))
        index=defaultdict(list,{str(b.destination(job["rows"][0])):[dict(self.ep,Id="new",SeriesId="newshow")]})
        b.destination(job["rows"][0]).with_suffix(".fr.srt").unlink()
        before=b.handle("history",[])
        self.assertEqual(before["pending"],1)
        with self.assertRaises(RuntimeError):
            b.handle("verifyAll",["bad"])
        with patch.object(w,"shows",return_value=[dict(self.show,id="newshow",path=str(self.new))]),patch.object(w,"lookup_index",return_value=index):
            result=b.handle("verifyAll",[before["token"]])
        self.assertEqual(result["verification"]["validated"],1)
        self.assertEqual(result["verification"]["items"],1)
        self.assertNotIn("token",result)
        self.assertEqual(len(b.handle("history",[])["jobs"][0]["sidecarWarnings"]),1)
        self.assertEqual(b.handle("history",[])["jobs"][0]["state"],"verified")
        self.assertFalse(self.src.exists())

    def test_bulk_conflict_and_resume(self):
        def job(i):
            return dict(id=str(i)*32,date=i,state="pending",tree=True,snapshots=[{}],rows=[dict(source=str(i),label=str(i))])
        jobs=[job(1),job(2),job(3)]
        def finish(j,action,**kw):
            if j["date"]==2:
                raise RuntimeError("Historique plus récent")
            j["state"]="verified"
        with patch.object(w,"lookup_index",return_value={}) as fetch, patch.object(w,"shows",return_value=[]),patch.object(w,"finish",side_effect=finish):
            result=b.verify_pending(jobs,[b.pending_token(jobs)])
            fetch.assert_called_once()
        self.assertEqual(result["pending"],1)
        self.assertEqual(result["verification"]["validated"],2)
        self.assertEqual(result["verification"]["issues"][0]["label"],"2")
        self.assertEqual(b.pending_jobs(jobs),[jobs[1]])

    def test_bulk_pause_on_playback(self):
        job=tree.apply(tree.plan(self.show,[self.ep]))
        with patch.object(b,"idle",side_effect=[None,b.BusyError(["Lecture"])]):
            result=b.verify_pending([job],[b.pending_token([job])])
        self.assertIn("Lecture",result["verification"]["paused"])
        self.assertEqual(result["pending"],1)
