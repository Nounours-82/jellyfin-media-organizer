import os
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
