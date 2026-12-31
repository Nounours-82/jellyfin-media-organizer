import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import diagnostics as diag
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

    def test_case_only_rename(self):
        same=self.src.with_name("title - S01E01.mkv")
        self.src.rename(same)
        group=tree.plan(self.show,[dict(self.ep,Path=str(same))])
        job=tree.apply(group)
        self.assertTrue((self.new/"Saison 01"/"Title - S01E01.mkv").exists())
        tree.restore(job)
        self.assertTrue(same.exists())

    def test_residual_reversible_and_stale(self):
        residual=self.old.parent/"Residual"
        residual.mkdir()
        (residual/"poster.jpg").write_bytes(b"poster")
        other=dict(self.show,path=str(residual),id="other")
        with patch.object(w,"shows",return_value=[self.show,other]),patch.object(w,"episodes",return_value=[
                dict(self.ep,SeriesId=self.show["id"])]),patch.object(b,"QUARANTINE",b.ROOT/".isolated"):
            preview=b.handle("treePreview",[])["groups"]
            self.assertEqual(len(preview),1)
            key=preview[0]["ticket"]
            (residual/"extra.mkv").touch()
            with self.assertRaises(RuntimeError):
                b.handle("residualMove",[key])
            (residual/"extra.mkv").unlink()
            (residual/"trailers").mkdir()
            (residual/"trailers"/"demo.mp4").write_bytes(b"trailer")
            key=b.handle("treePreview",[])["groups"][0]["ticket"]
            b.handle("residualMove",[key])
            self.assertFalse(residual.exists())
            self.assertTrue(self.src.exists())
            job=b.handle("history",[])["jobs"][0]
            self.assertEqual(job["kind"],"residual")
            residual.mkdir()
            with self.assertRaises(RuntimeError):
                b.handle("residualRestore",[job["id"]])
            residual.rmdir()
            b.handle("residualRestore",[job["id"]])
            self.assertEqual((residual/"poster.jpg").read_bytes(),b"poster")
            self.assertEqual((residual/"trailers"/"demo.mp4").read_bytes(),b"trailer")

    def test_compact_numbering(self):
        path=self.src.with_name("Old S0101.mkv")
        self.src.rename(path)
        path.with_suffix(".nfo").touch()
        ep=dict(self.ep,Path=str(path),ParentIndexNumber=None,IndexNumber=None,ProviderIds={})
        with self.assertRaises(RuntimeError):
            diag.compact(self.show,[dict(ep,IndexNumber=3)])
        group=diag.compact(self.show,[ep])
        job=tree.apply(group)
        new=path.with_name("Old - S01E01.mkv")
        self.assertTrue(new.with_suffix(".nfo").exists())
        from collections import defaultdict
        idx=defaultdict(list,{str(new):[dict(self.ep,Id="new",SeriesId="id")]})
        w.finish(job,"verify",idx,parents=[self.show])
        self.assertEqual(job["state"],"verified")
        tree.restore(job)
        self.assertTrue(path.exists())

    def test_number_without_season(self):
        path=self.src.with_name("Old - 01 - Mystic Falls.avi")
        self.src.rename(path)
        ep=dict(self.ep,Path=str(path),ParentIndexNumber=None,IndexNumber=None)
        group=diag.compact(self.show,[ep])
        self.assertEqual(Path(group["tree"][0][1]).name,"Old - S01E01 - Mystic Falls.avi")
        with self.assertRaises(RuntimeError):
            diag.compact(self.show,[dict(ep,ParentIndexNumber=2)])

    def test_season_folder_names(self):
        for name in ("Saison 1","season_01","Old S01","Old - Saison 1 [1080p]"):
            self.assertEqual(w.season_folder(name),1,name)
        for name in ("Bonus","Saison 1 S02","S0101"):
            self.assertIsNone(w.season_folder(name),name)

    def test_double_episode_roundtrip(self):
        path=self.src.with_name("Old.S09E19E20.FINAL.mkv")
        self.src.rename(path)
        ep=dict(self.ep,Path=str(path),ParentIndexNumber=9,IndexNumber=19,IndexNumberEnd=20)
        group=tree.plan(self.show,[ep])
        job=tree.apply(group)
        dest=self.new/"Saison 09"/"Title - S09E19-E20.mkv"
        self.assertTrue(dest.exists())
        from collections import defaultdict
        item=dict(ep,Path=str(dest),Id="new",SeriesId="newshow")
        parents=[dict(self.show,id="newshow",path=str(self.new))]
        with self.assertRaises(RuntimeError):
            w.finish(job,"verify",defaultdict(list,{str(dest):[dict(item,IndexNumberEnd=None)]}),parents=parents)
        w.finish(job,"verify",defaultdict(list,{str(dest):[item]}),parents=parents)
        self.assertEqual(job["state"],"verified")
        self.assertIn("<episodenumberend>20<",w.local_nfo({},job["rows"][0]))

    def test_double_episode_limits(self):
        self.assertEqual(w.episode_span("X S01E01-E02"),(1,1,2))
        self.assertIsNone(w.episode_span("X S01E01E03"))
        path=self.src.with_name("Old.S01E01E02.mkv")
        self.src.rename(path)
        ep=dict(self.ep,Path=str(path))
        with self.assertRaises(RuntimeError):
            tree.plan(self.show,[ep])

    def test_box_comparison_uses_ids(self):
        boxes=[dict(Id=i,Name=i,ProviderIds={"Tmdb":"123"}) for i in ("a","b")]
        film=dict(Id="x",Name="One")
        for second in ("x","y"):
            with patch.object(b,"items",side_effect=[boxes,[film],[dict(film,Id=second)]]):
                self.assertEqual(diag.box_audit()["groups"][0]["identical"],second=="x")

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

    def test_workspace_reuses_only_unchanged_summaries(self):
        job=tree.apply(tree.plan(self.show,[self.ep]))
        api={"/ScheduledTasks":[dict(Key="RefreshLibrary",State="Idle")],
             "/Sessions":[],"/Library/VirtualFolders":[]}
        with patch.object(b,"api",side_effect=api.__getitem__):
            d=b.workspace()
            self.assertEqual(d["token"],b.pending_token([job]))
            self.assertEqual((d["pending"],d["total"]),(1,1))
            self.assertNotIn("rows",d["lots"][0])
            self.assertNotIn("snapshots",d["lots"][0])
            original=Path.read_text
            def check(p):
                self.assertFalse(p.name.startswith("lot-"))
                return original(p)
            with patch.object(Path,"read_text",check):
                self.assertEqual(b.workspace()["token"],d["token"])
            job["state"]="verified"
            b.save(job)
            self.assertEqual(b.workspace()["pending"],0)
            (b.STATE/("lot-"+job["id"]+".json")).unlink()
            self.assertEqual(b.compact_jobs(),[])

    def test_journal_auto_once(self):
        job=tree.apply(tree.plan(self.show,[self.ep]))
        token=b.pending_token([job])
        scan=dict(running=True,end="old",status="Completed",percent=45)
        with patch.object(b,"journal_scan",side_effect=lambda:dict(scan)),patch.object(
                b,"blockers",return_value=[]) as blocked,patch.object(b,"verify_pending",
                return_value=dict(verification=dict(validated=1,total=1))) as verify:
            b.handle("autoArm",[token])
            self.assertEqual(b.handle("journalStatus",[])["queued"],token)
            b.handle("autoTick",[])
            verify.assert_not_called()
            scan.update(running=False,end="new")
            blocked.return_value=["Lecture"]
            b.handle("autoTick",[])
            verify.assert_not_called()
            blocked.return_value=[]
            b.handle("autoTick",[])
            b.handle("autoTick",[])
            verify.assert_called_once()
            self.assertNotIn("queued",b.handle("journalStatus",[]))

    def test_journal_auto_cancel_failure_and_changed_jobs(self):
        job=tree.apply(tree.plan(self.show,[self.ep]))
        token=b.pending_token([job])
        scan=dict(running=True,end="old",status="Completed")
        with patch.object(b,"journal_scan",side_effect=lambda:dict(scan)),patch.object(b,"verify_pending") as verify:
            b.handle("autoArm",[token])
            b.handle("autoCancel",[token])
            b.handle("autoTick",[])
            b.handle("autoArm",[token])
            scan.update(running=False,end="new",status="Cancelled")
            b.handle("autoTick",[])
            self.assertNotIn("queued",b.handle("journalStatus",[]))
            scan.update(running=True)
            b.handle("autoArm",[token])
            job["state"]="verified"
            b.save(job)
            b.handle("autoTick",[])
            self.assertNotIn("queued",b.handle("journalStatus",[]))
            verify.assert_not_called()

    def test_journal_library_refresh_requires_stable_idle(self):
        job=tree.apply(tree.plan(self.show,[self.ep]))
        token=b.pending_token([job])
        task=dict(Key="RefreshLibrary",State="Idle")
        library=dict(Name="Séries",RefreshStatus="Active",RefreshProgress=61)
        responses={"/ScheduledTasks":[task],"/Library/VirtualFolders":[library]}
        with patch.object(b,"api",side_effect=responses.__getitem__),patch.object(
                b,"blockers",return_value=[]),patch.object(b,"verify_pending",
                return_value=dict(verification=dict(validated=1,total=1))) as verify:
            self.assertEqual(b.journal_scan()["percent"],61)
            b.handle("autoArm",[token])
            library["RefreshStatus"]="Idle"
            b.handle("autoTick",[])
            verify.assert_not_called()
            library["RefreshStatus"]="Active"
            b.handle("autoTick",[])
            library["RefreshStatus"]="Idle"
            b.handle("autoTick",[])
            verify.assert_not_called()
            with patch.object(b.time,"time",return_value=b.time.time()+6):
                b.handle("autoTick",[])
            verify.assert_called_once()

    def test_bulk_pause_on_playback(self):
        job=tree.apply(tree.plan(self.show,[self.ep]))
        with patch.object(b,"idle",side_effect=[None,b.BusyError(["Lecture"])]):
            result=b.verify_pending([job],[b.pending_token([job])])
        self.assertIn("Lecture",result["verification"]["paused"])
        self.assertEqual(result["pending"],1)
