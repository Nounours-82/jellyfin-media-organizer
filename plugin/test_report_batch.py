import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import maintenance as m
import workflows as w


class ReportBatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        (root/"state"/"reports").mkdir(parents=True)
        self.base = root/"Films"
        self.base.mkdir()
        self.files = [self.base/"Example.avi",self.base/"Example.mkv",self.base/"Example (2020) [tmdbid-1]"/"Example.mkv"]
        self.files[-1].parent.mkdir()
        index = {}
        for i,p in enumerate(self.files):
            p.write_bytes(b"movie"*(i+1))
            index[str(p)]=(dict(Id=str(i),Name="Example",ProviderIds={"Tmdb":"1"},MediaSources=[{}]),"")
        for folder in ("First","Second"):
            p=self.base/folder/"trailers"/"same.mp4"
            p.parent.mkdir(parents=True)
            p.write_bytes(b"trailer")
        def technical(p,profile):
            i=self.files.index(p)
            profile.update(width=[640,1280,1920][i],height=[360,720,1080][i],
                           duration=5600,audio=[("fre",2,"aac")],subs=["eng"] if i==0 else [],transfer="bt709")
            return str(profile["height"])
        for mock in (patch.multiple(b, ROOT=root, STATE=root/"state", QUARANTINE=root/".quarantine",
                                    idle=lambda:None,catalog=lambda:index, refresh=lambda job:"OK"),
                     patch.multiple(w,technical=technical,snapshot=lambda rows:[dict(groups={},users={}) for r in rows])):
            mock.start()
            self.addCleanup(mock.stop)
        m.publish()
        self.keys={r["comparison"]:r["reviewId"] for r in m.latest_report()["review"]}
        self.data=b.handle("reportChoices",list(self.keys.values()))["groups"]

    def test_quality_and_duplicate_one_refresh(self):
        k=self.keys["versions"]
        group=self.data[k]
        self.assertEqual(next(f["path"] for f in group["files"] if f.get("keep")),str(self.files[-1]))
        choice,=[f["choice"] for f in group["files"] if f.get("choice") and not f["warnings"]]
        d=self.keys["duplicate"]
        trailer=self.data[d]["files"][0]
        with patch.object(m,"publish",return_value="new") as publish,patch.object(b,"refresh",return_value="OK") as refresh:
            result=b.handle("reportBatch",[d,trailer["choice"],k,choice])
            self.assertEqual(result["name"],"new")
            publish.assert_called_once()
            refresh.assert_called_once()
        self.assertTrue(self.files[0].exists())
        self.assertTrue(self.files[-1].exists())
        self.assertFalse(self.files[1].exists())
        self.assertFalse(Path(trailer["path"]).exists())
        job=json.loads(next(b.STATE.glob("lot-*.json")).read_text())
        b.handle("restore",[job["id"]])
        self.assertTrue(self.files[1].exists())

    def test_reject_all_copies_and_stale_reference(self):
        d=self.keys["duplicate"]
        a,c=self.data[d]["files"]
        with self.assertRaises(RuntimeError):
            b.handle("reportBatch",[d,a["choice"],d,c["choice"]])
        k=self.keys["versions"]
        self.files[-1].write_bytes(b"replacement")
        with self.assertRaises(RuntimeError):
            b.handle("reportBatch",[d,a["choice"],k,self.data[k]["files"][1]["choice"]])
        self.assertTrue(Path(a["path"]).exists())
        self.assertFalse(m.ledger())

    def test_manual_reference_and_history(self):
        k=self.keys["versions"]
        alternative=self.data[k]["alternatives"][0]
        self.assertEqual(next(f["path"] for f in alternative["files"] if f.get("keep")),str(self.files[1]))
        other=next(f for f in alternative["files"] if f.get("choice"))
        with patch.object(w,"snapshot",return_value=[dict(groups={},users={}),dict(groups={"a":1},users={})]):
            with self.assertRaisesRegex(RuntimeError,"coffret"):
                b.handle("reportBatch",[k,other["choice"]])
        self.assertTrue(all(f.exists() for f in self.files))

    def test_ignore_batch(self):
        ids=list(self.keys.values())
        self.assertEqual(set(b.handle("ignoreMedia",ids)["ignored"]),set(ids))
        self.assertEqual(b.handle("unignoreMedia",ids)["ignored"],[])
