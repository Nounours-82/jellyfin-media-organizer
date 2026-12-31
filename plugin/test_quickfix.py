import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import quickfix
import workflows as w


class QuickFixTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        (root/"state").mkdir()
        self.show=root/"Serie"/"Show"
        season=self.show/"Saison 1"
        season.mkdir(parents=True)
        self.first=season/"Show - 01 - Pilot.avi"
        self.first.write_bytes(b"one")
        self.sub=season/"Show - 01 - Pilot.fr.srt"
        self.sub.write_bytes(b"sub")
        self.second=season/"Show - 02 - Next.avi"
        self.second.write_bytes(b"two")
        self.sessions=[]
        for guard in (patch.multiple(b,STATE=root/"state",api=lambda path,*a:self.sessions if path=="/Sessions" else {}),
                      patch.object(w,"shows",return_value=[dict(id="id",path=str(self.show))])):
            guard.start()
            self.addCleanup(guard.stop)

    def files(self):
        return quickfix.problems(self.show,set())

    def request(self,*names):
        return ["id",*(v for f,name in zip(self.files(),names) for v in (f["token"],name))]

    def test_suggests_season_from_folder(self):
        self.assertEqual([f["proposed"] for f in self.files()],
                         ["Show - S01E01 - Pilot","Show - S01E02 - Next"])

    def test_rename_with_subtitles_then_undo(self):
        result=quickfix.rename(self.request("Show - S01E01 - Pilot","Show - S01E02 - Next"),[])
        self.assertTrue(self.first.with_name("Show - S01E01 - Pilot.fr.srt").exists())
        self.assertFalse(self.first.exists() or self.second.exists())
        quickfix.undo([result["undo"]],[])
        self.assertTrue(self.first.exists() and self.sub.exists() and self.second.exists())

    def test_refuses_unsafe_or_taken_names(self):
        for name in ("../out","a/b",".hidden","Show - 02 - Next"):
            with self.assertRaises(RuntimeError,msg=name):
                quickfix.rename(self.request(name),[])
        with self.assertRaises(RuntimeError):
            quickfix.rename(self.request("Same","Same"),[])
        self.assertTrue(self.first.exists() and self.second.exists())

    def test_refuses_file_being_played_or_pending(self):
        self.sessions=[{"NowPlayingItem":{"Path":str(self.first)}}]
        with self.assertRaises(RuntimeError):
            quickfix.rename(self.request("New"),[])
        self.sessions=[]
        job=dict(state="pending",rows=[dict(source=str(self.first),target=str(self.show))])
        with self.assertRaises(RuntimeError):
            quickfix.rename(self.request("New"),[job])
        self.assertTrue(self.first.exists())

    def test_proposes_standard_name_for_double_episode(self):
        self.first.with_name("The.Show.S01E19E20.FiNAL.1080p.mkv").touch()
        proposed={f["name"]:f["proposed"] for f in self.files()}
        self.assertEqual(proposed["The.Show.S01E19E20.FiNAL.1080p"],"Show - S01E19-E20")

    def parts(self):
        a=self.first.with_name("csi.s01e05.part.1.multi.mkv"); a.write_bytes(b"A")
        c=a.with_name("csi.s01e05.part.2.multi.mkv"); c.write_bytes(b"B")
        files={f["part"]:f for f in self.files() if f.get("merge")}
        return a,c,["id",files[2]["token"],files[1]["token"]]

    def fake(self,duration=20,tracks=("h264",)):
        return (patch.object(quickfix,"probe",side_effect=lambda p:(tracks,duration if p.suffix==".part" else 10)),
                patch.object(quickfix,"concat",side_effect=lambda src,out:out.write_bytes(b"".join(p.read_bytes() for p in src))),
                patch.object(b,"ROOT",self.show.parent.parent))

    def test_merge_parts_in_order_then_undo(self):
        a,c,ids=self.parts()
        out=a.with_name("Show - S01E05.mkv")
        p,f,r=self.fake()
        with p,f,r:
            result=quickfix.merge(ids,[])
            self.assertEqual(out.read_bytes(),b"AB")
            self.assertFalse(a.exists() or c.exists())
            quickfix.undo([result["undo"]],[])
        self.assertTrue(a.exists() and c.exists() and not out.exists())

    def test_merge_keeps_originals_on_bad_duration(self):
        a,c,ids=self.parts()
        p,f,r=self.fake(duration=11)
        with p,f,r, self.assertRaises(RuntimeError):
            quickfix.merge(ids,[])
        self.assertTrue(a.exists() and c.exists())
        self.assertEqual(list(a.parent.glob(".organizer-*")),[])

    def test_merge_refuses_unrelated_files(self):
        ids=["id",*(f["token"] for f in self.files())]
        with self.assertRaises(RuntimeError):
            quickfix.merge(ids,[])

    def test_lists_files_sharing_a_number(self):
        a=self.first.with_name("Show.S01E01.mkv")
        a.touch()
        part=a.with_name("Show.S01E01.part.2.mkv")
        part.touch()
        issues={f["name"]:f["issue"] for f in quickfix.problems(self.show,{str(a)})}
        self.assertEqual(issues["Show.S01E01"],"Même numéro qu’un fichier à corriger")
        self.assertEqual(issues["Show.S01E01.part.2"],"Non reconnu par Jellyfin")
