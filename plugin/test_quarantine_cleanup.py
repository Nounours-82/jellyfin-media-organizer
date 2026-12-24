import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import maintenance as m


class PurgeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        mock=patch.multiple(b, ROOT=root, STATE=root/"state", QUARANTINE=root/".quarantine", idle=lambda:None)
        mock.start()
        self.addCleanup(mock.stop)
        b.STATE.mkdir()
        self.base=root/"Films"
        self.base.mkdir()
        self.key="a"*32
        self.folder=b.QUARANTINE/self.key

    def isolate(self,*paths):
        m.move(dict(id=self.key,date=time.time(),archive=False,
                    entries=[(str(p),m.signature(p)) for p in paths]))

    def test_preview_confirm_archive_and_unknown(self):
        path=self.base/"a.trickplay"
        (path/"sub").mkdir(parents=True)
        (path/"sub"/"frame.jpg").write_bytes(b"example")
        self.isolate(path)
        archive=b.STATE/"reports"
        archive.mkdir()
        report=archive/"report.json"
        report.write_text("{}")
        m.move(dict(id="b"*32,date=time.time(),archive=True,entries=[(str(report),m.signature(report))]))
        unknown=b.QUARANTINE/"unknown"
        unknown.write_text("untouched")
        plan=b.handle("previewPurge",[])
        self.assertEqual((plan["count"],plan["size"]),(1,7))
        with self.assertRaises(RuntimeError):
            b.handle("emptyQuarantine",["bad"])
        self.assertTrue(self.folder.exists())
        b.handle("emptyQuarantine",[plan["token"]])
        self.assertFalse(self.folder.exists())
        self.assertTrue(unknown.exists())
        self.assertEqual(len(b.handle("maintenanceLog",[])["jobs"]),1)
        with self.assertRaises(RuntimeError):
            b.handle("recoverMedia",[self.key])

    def test_changes_and_links_block(self):
        p=self.base/"Thumbs.db"
        p.write_text("old")
        self.isolate(p)
        token=b.handle("previewPurge",[])["token"]
        (self.folder/"0.db").write_text("different")
        with self.assertRaises(RuntimeError):
            b.handle("emptyQuarantine",[token])
        (self.folder/"0.db").unlink()
        p.write_text("original")
        (self.folder/"0.db").symlink_to(p)
        self.assertEqual(b.handle("previewPurge",[])["count"],0)
        self.assertEqual(p.read_text(),"original")

    def test_trailer_requires_verified_copy(self):
        a=self.base/"a"/"trailers"/"t.mp4"
        c=self.base/"b"/"trailers"/"t.mp4"
        for path in (a,c):
            path.parent.mkdir(parents=True)
            path.write_bytes(b"same")
        self.isolate(a)
        plan=b.handle("previewPurge",[])
        self.assertEqual(plan["count"],1)
        c.write_bytes(b"fake")
        with self.assertRaises(RuntimeError):
            b.handle("emptyQuarantine",[plan["token"]])
        self.assertTrue((self.folder/"0.mp4").exists())

    def test_duplicate_retention(self):
        keep=self.base/"keep.mp4"
        keep.write_bytes(b"same")
        src=self.base/"copy.mp4"
        self.folder.mkdir(parents=True)
        copy=self.folder/src.name
        copy.write_bytes(b"same")
        mark=b.stamp(copy)
        row=dict(source=str(src),keep=str(keep),files=[[copy.name,mark]],digest=hashlib.sha256(b"same").hexdigest())
        job=dict(id=self.key,state="isolated",kind="duplicate",date=time.time(),rows=[row],signature=mark)
        b.save(job)
        self.assertEqual(b.handle("previewPurge",[])["count"],0)
        job["date"]-=b.RETENTION+1
        b.save(job)
        plan=b.handle("previewPurge",[])
        b.handle("emptyQuarantine",[plan["token"]])
        self.assertEqual(keep.read_bytes(),b"same")
        self.assertFalse(copy.exists())
        self.assertEqual(json.loads((b.STATE/("lot-"+self.key+".json")).read_text())["state"],"purged")
