import os
import fcntl
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import maintenance as m


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.base = root/"Films"
        self.base.mkdir()
        (root/"state"/"reports").mkdir(parents=True)
        guard = patch.multiple(b, ROOT=root, STATE=root/"state", QUARANTINE=root/".quarantine",
                               idle=lambda:None)
        guard.start()
        self.addCleanup(guard.stop)

    def old(self, p):
        date = time.time() - 40*m.DAY
        os.utime(p, (date,date))
        return p

    def test_isolate_and_restore(self):
        cache = self.base/"Thumbs.db"
        cache.write_bytes(b"cache")
        self.old(cache)
        art = self.base/"missing.trickplay"
        art.mkdir()
        (art/"1.jpg").touch()
        self.old(art)
        (self.base/"movie.part").touch()
        (self.base/"movie.mkv").write_bytes(b"video")
        result, keys = m.inventory()
        self.assertEqual(len(keys),2)
        b.handle("isolateMedia",list(keys))
        self.assertFalse(art.exists())
        self.assertFalse(cache.exists())
        self.assertTrue((self.base/"movie.part").exists())
        self.assertTrue((self.base/"movie.mkv").exists())
        job = b.handle("maintenanceLog",[])["jobs"][0]
        cache.touch()
        with self.assertRaises(RuntimeError):
            b.handle("recoverMedia",[job["id"]])
        cache.unlink()
        b.handle("recoverMedia",[job["id"]])
        self.assertTrue((art/"1.jpg").exists())
        self.assertEqual(cache.read_bytes(),b"cache")

    def test_protection(self):
        cache = self.base/".DS_Store"
        cache.touch()
        self.assertFalse(m.inventory()[1])
        self.old(cache)
        keys = list(m.inventory()[1])
        cache.write_bytes(b"new")
        with self.assertRaises(RuntimeError):
            b.handle("isolateMedia",keys)
        folder = self.base/"danger.trickplay"
        folder.mkdir()
        (folder/"video.mkv").touch()
        self.old(folder)
        self.assertFalse(m.inventory()[1])

    def test_reports(self):
        reports = b.STATE/"reports"
        for day in ("01","02"):
            p = reports/("scan-202501"+day+"T000000Z.json")
            p.touch()
            self.old(p)
        b.handle("archiveReports",[])
        self.assertEqual(list(reports.iterdir()),[p])
        job = b.handle("maintenanceLog",[])["jobs"][0]
        b.handle("recoverMedia",[job["id"]])
        self.assertEqual(len(list(reports.iterdir())),2)

    def test_partial_and_ignore(self):
        part = self.base/"clip.mp4.part"
        part.write_bytes(b"partial")
        complete = self.base/"clip.mp4"
        complete.write_bytes(b"complete")
        self.assertFalse(m.inventory()[1])
        self.old(part)
        m.publish()
        review = m.inventory()[0]["review"][0]
        self.assertTrue(review["partial"])
        key = review["reviewId"]
        target = review["maintenanceId"]
        self.assertIn(key,b.handle("ignoreMedia",[key])["ignored"])
        with self.assertRaises(RuntimeError):
            b.handle("isolateMedia",[target])
        self.assertIn(key,b.handle("maintenanceLog",[])["ignored"])
        b.handle("unignoreMedia",[key])
        with part.open("r+b") as stream:
            fcntl.flock(stream,fcntl.LOCK_EX)
            with self.assertRaisesRegex(RuntimeError,"verrou"):
                b.handle("isolateMedia",[target])
        with patch.object(m.time,"sleep",side_effect=lambda n:part.write_bytes(b"new")):
            with self.assertRaises(RuntimeError):
                b.handle("isolateMedia",[target])
        self.assertTrue(part.exists())
        self.old(part)
        with patch.object(m.time,"sleep"):
            b.handle("isolateMedia",list(m.inventory()[1]))
        self.assertFalse(part.exists())
        self.assertEqual(complete.read_bytes(),b"complete")

    def test_partial_without_final(self):
        p = self.base/"trailer.mp4.part"
        p.write_bytes(b"part")
        self.old(p)
        report, valid = m.inventory()
        self.assertFalse(valid)
        self.assertIn("vidéo finale",report["review"][0]["protected"])

    def test_trailer_comparison(self):
        copies = [self.base/title/"trailers"/"same.mp4" for title in ("a","b")]
        for x in copies:
            x.parent.mkdir(parents=True)
            x.write_bytes(b"identical")
        art = copies[0].with_suffix(".trickplay")
        art.mkdir()
        (art/"1.jpg").touch()
        m.publish()
        key = m.inventory()[0]["review"][0]["reviewId"]
        with patch.object(m.w,"technical",return_value="1080p"):
            result = b.handle("compareMedia",[key])
        self.assertEqual(result["kind"],"isolateTrailer")
        choice = next(f["choice"] for f in result["files"] if f["path"]==str(copies[0]))
        with self.assertRaises(RuntimeError):
            b.handle("isolateTrailer",[key,"0"*64])
        b.handle("isolateTrailer",[key,choice])
        self.assertFalse(copies[0].exists())
        self.assertFalse(art.exists())
        self.assertTrue(copies[1].exists())
        job = b.handle("maintenanceLog",[])["jobs"][0]
        b.handle("recoverMedia",[job["id"]])
        self.assertTrue((art/"1.jpg").exists())
        self.assertEqual(copies[0].read_bytes(),copies[1].read_bytes())

    def test_stale_group(self):
        for name in ("a","b"):
            path=self.base/name/"trailers"/"preview.mp4"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"original")
        m.publish()
        key=m.inventory()[0]["review"][0]["reviewId"]
        path.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            b.handle("isolateTrailer",[key,b.identity(str(path))])
        self.assertFalse(m.ledger())

    def test_versions_no_verified_match(self):
        for ext in (".mkv",".avi"):
            (self.base/("Example"+ext)).write_text(ext)
        m.publish()
        key=m.inventory()[0]["review"][0]["reviewId"]
        with patch.object(m.w,"technical",return_value="720p"), patch.object(m.w,"quality_plan",return_value=[]):
            result=b.handle("compareMedia",[key])
            self.assertEqual(len(result["files"]),2)
            self.assertIn("TMDb",result["reason"])
            with self.assertRaises(RuntimeError):
                b.handle("preferMedia",[key,"a"*64])
