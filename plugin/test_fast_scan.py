import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import fast_scan as fast


class FastScanTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.flags=fast.bulk_scan.FLAGS
        self.libs=[dict(ItemId=str(i)*32,Name=str(i),CollectionType=t,RefreshStatus="Idle",
                        Locations=[str(i)],LibraryOptions={self.flags[0]:True,self.flags[1]:False,"Enabled":i!=2})
                   for i,t in enumerate(("movies","tvshows","movies","boxsets"))]
        self.posts=[]
        self.phase="Idle"
        self.last={}
        self.reject=False
        def api(path,method="GET",data=None):
            if path=="/Library/VirtualFolders":
                return self.libs
            if path=="/ScheduledTasks":
                return [dict(Key="RefreshLibrary",Id="task",State=self.phase,LastExecutionResult=self.last)]
            if data:
                options=data["LibraryOptions"]
                if self.reject and options[self.flags[0]]:
                    raise TimeoutError()
                self.libs[int(data["Id"][0])]["LibraryOptions"]=options
                return
            self.posts.append(path)
            self.phase="Running"
        mock=patch.multiple(b,STATE=Path(tmp.name),api=api,idle=lambda:None)
        mock.start()
        self.addCleanup(mock.stop)

    def test_complete_and_cancel(self):
        for final,expected in [("Completed","finished"),("Cancelled","cancelled")]:
            def tick(_):
                self.assertEqual([x["LibraryOptions"][self.flags[0]] for x in self.libs],[False,False,True,True])
                self.libs[0]["LibraryOptions"]["Other"]=42
                self.phase="Idle"
                self.last=dict(Status=final,EndTimeUtc=final)
            with patch.object(fast.time,"sleep",tick):
                self.assertEqual(fast.run([])["phase"],expected)
            self.assertTrue(all(x["LibraryOptions"][self.flags[0]] for x in self.libs))
            self.assertFalse(any(x["LibraryOptions"][self.flags[1]] for x in self.libs))
            self.assertEqual(self.libs[0]["LibraryOptions"]["Other"],42)
            self.assertFalse(fast.status()["pendingRestore"])
        self.assertEqual(self.posts,["/ScheduledTasks/Running/task"]*2)

    def test_targeted(self):
        lib=self.libs[1]
        def tick(_):
            self.assertTrue(self.libs[0]["LibraryOptions"][self.flags[0]])
            self.assertFalse(lib["LibraryOptions"][self.flags[0]])
            lib["RefreshStatus"]="Idle"
        def started(key,prev,report):
            lib["RefreshStatus"]="Active"
            lib["RefreshProgress"]=40
            return observe(key,prev,report)
        observe=fast.observe
        with patch.object(fast.time,"sleep",tick),patch.object(fast,"observe",started):
            self.assertEqual(fast.run([lib["ItemId"]])["phase"],"idle")
        self.assertEqual(len(self.posts),1)
        self.assertTrue(self.posts[0].startswith("/Items/"+lib["ItemId"]+"/Refresh?"))
        self.assertIn("Recursive=true",self.posts[0])

    def test_invalid_or_busy(self):
        for i in ("2","3","4"):
            with self.assertRaises(RuntimeError):
                fast.run([i*32])
        with patch.object(b,"idle",side_effect=b.BusyError(["Lecture"])):
            with self.assertRaises(b.BusyError):
                fast.run([])
        self.assertFalse(self.posts)

    def test_restore_after_api_failure(self):
        self.reject=True
        with patch.object(fast,"observe",side_effect=TimeoutError()),patch.object(fast.time,"sleep"):
            with self.assertRaises(RuntimeError):
                fast.run([])
        self.assertTrue(fast.status()["pendingRestore"])
        self.reject=False
        fast.recover()
        self.assertFalse(fast.status()["pendingRestore"])
        self.assertTrue(all(x["LibraryOptions"][self.flags[0]] for x in self.libs))
