import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import tracking as t


class TrackingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        state = patch.object(b,"STATE",self.root)
        state.start()
        self.addCleanup(state.stop)

    def test_idle_and_finished(self):
        self.assertEqual(t.dashboard()["phase"],"empty")
        state = dict(phase="finished", total=4, done=4, moved=4, queue=[])
        p = self.root/"series-run-test.json"
        p.write_text(json.dumps(state))
        p.with_suffix(".empty.json").write_text('["old"]')
        result = t.dashboard()
        self.assertEqual(result["removed"],1)
        self.assertEqual(result["verified"],4)

    def test_snapshot_and_cache(self):
        key="a"*32
        (self.root/"series-run-test.json").write_text(json.dumps(dict(
            phase="indexing",total=6,done=2,moved=6,queue=[key])))
        rows = [dict(source=str(i),target="/film",filename=str(i),providers={"Tmdb":"1"},
                     label="Test",episode=False) for i in range(4)]
        (self.root/("lot-"+key+".json")).write_text(json.dumps(dict(rows=rows)))
        from collections import defaultdict
        idx = defaultdict(list)
        for i, ids in enumerate([{"Tmdb":"1"},{},{"Tmdb":"2"}]):
            idx["/film/"+str(i)] = [dict(Id=str(i),ProviderIds=ids)]
        with patch.object(t.w,"lookup_index",return_value=idx) as lookup:
            for _ in range(2):
                result = t.dashboard()
                self.assertEqual([result[k] for k in ("ready","incomplete","conflicts","paths")],[1]*4)
            self.assertEqual(lookup.call_count,1)

    def test_estimate(self):
        _,rate,eta=t.trend([[10,50]],70,80,90)
        self.assertEqual((rate,eta),(30,180))
        for points in ([],[[10,80]],[[10,90]],[[55,20]]):
            self.assertEqual(t.trend(points,70,80,90)[1:],(None,None))

    def test_native(self):
        (self.root/"series-batch.json").write_text(json.dumps(dict(
            phase="moving",total=10,moved=4,verified=0,groups=[dict(job="a"*32)])))
        self.assertEqual(t.dashboard()["moved"],4)
        (self.root/"series-batch.json").unlink()
        (self.root/"films-batch.json").write_text(json.dumps(dict(
            phase="finished",changes=[{}],removed=[])))
        self.assertEqual(t.dashboard()["verified"],1)
