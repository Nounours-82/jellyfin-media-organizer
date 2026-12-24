import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import bulk_scan as scan


class BulkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.options = dict(zip(scan.FLAGS, (True, False)))
        self.posts = []

        def api(path, method="GET", data=None):
            if path == "/Library/VirtualFolders":
                return [dict(ItemId="a", Locations=["Films"], LibraryOptions=self.options.copy())]
            if path == "/ScheduledTasks":
                return [dict(Key="RefreshTrickplayImages", State="Idle", Id="tp")]
            if data:
                self.options.update(data["LibraryOptions"])
            else:
                self.posts.append(path)

        mocks = patch.multiple(b, ROOT=root, STATE=root, api=api, idle=lambda:None)
        mocks.start()
        self.addCleanup(mocks.stop)

    def test_restore_on_failure_preserves_other_settings(self):
        with self.assertRaises(TimeoutError):
            with scan.lightweight("Films"):
                self.assertFalse(any(self.options.values()))
                self.options["Other"] = 1
                raise TimeoutError()
        self.assertEqual(self.options, {scan.FLAGS[0]:True, scan.FLAGS[1]:False, "Other":1})
        self.assertFalse((b.STATE/"scan-restore.json").exists())

    def test_only_complete_batch_requests_generation(self):
        path = b.STATE/"state.json"
        path.write_text("{}")
        scan.complete(dict(phase="verifying", missingPreviews=1), path)
        scan.complete(dict(phase="finished", missingPreviews=0), path)
        self.assertFalse(self.posts)
        scan.complete(dict(phase="finished", missingPreviews=18), path)
        self.assertEqual(self.posts, ["/ScheduledTasks/Running/tp"])
        self.assertIn("previewMessage", json.loads(path.read_text()))

    def test_busy(self):
        with patch.object(b, "idle", side_effect=b.BusyError(["Lecture"])):
            self.assertIn("Lancez", scan.regenerate())
        self.assertFalse(self.posts)

    def test_only_absent_trickplay_is_deferred(self):
        base = b.ROOT/"Films"
        dest = base/"Film"
        dest.mkdir(parents=True)
        files = [[name, []] for name in ("abc.trickplay","abc.srt","abc.mkv")]
        row = dict(library="Films", source=str(base/"abc.mkv"), target=str(dest), files=files)
        job = dict(rows=[row], state="pending")
        with self.assertRaises(FileNotFoundError):
            scan.verify(job, {})
        self.assertEqual(len(job["rows"][0]["files"]), 3)
        with patch.object(scan.w, "finish"):
            scan.verify(job, {})
        self.assertEqual(job["rows"][0]["files"], files[1:])
        self.assertEqual(job["deferredTrickplay"][0]["path"], str(dest/"abc.trickplay"))
        (base/"abc.trickplay").mkdir()
        with self.assertRaises(RuntimeError):
            scan.verify(dict(rows=[row]), {})
