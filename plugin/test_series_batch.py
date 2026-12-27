import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import batches as b
import series_batch as sb
import workflows as w


class BulkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        (root/"state").mkdir()
        self.shows = []
        self.eps = {}
        for name in ("One", "Two"):
            folder = root/"Serie"/name
            old = folder/"old"
            old.mkdir(parents=True)
            video = old/"test.S01E01.mkv"
            video.write_bytes(b"episode")
            self.shows.append(dict(id=name, name=name, path=str(folder), providers={"Tmdb":name}))
            self.eps[name] = [dict(Name="Test", Id=name, SeriesId=name, Path=str(video),
                                   ParentIndexNumber=1, IndexNumber=1, ProviderIds={"Tvdb":name})]
        self.calls = []
        def api(path, method="GET"):
            self.calls.append((path, method))
            return [{"Locations":[str(root/"Serie")],"ItemId":"library"}]
        for patcher in (
            patch.multiple(b, ROOT=root, STATE=root/"state", idle=lambda:None, api=api),
            patch.multiple(w, shows=lambda:self.shows, episodes=lambda key:self.eps[key],
                           snapshot=lambda rows:[dict(users={"admin":{}},groups={})],
                           capture=lambda rows:[dict(ProviderIds=rows[0]["providers"])],
                           accounts=lambda:["admin"], restore_user=lambda *a:None, restore_groups=lambda *a:None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.state = sb.preview()
        self.state.update(phase="moving",run="test")

    def index(self):
        from collections import defaultdict
        result = defaultdict(list)
        for g in self.state["groups"]:
            r = sb.journal(g["job"])["rows"][0]
            key = str(b.destination(r))
            result[key].append(dict(self.eps[g["scope"]][0], Path=key))
        return result

    def test_scoped_preview_only_includes_selected_series(self):
        state = sb.preview(["One"])
        self.assertEqual([group["scope"] for group in state["groups"]], ["One"])
        self.assertEqual(state["total"], 1)
        self.assertEqual(state["groups"][0]["name"], "One")

    def test_interruption_and_conflict(self):
        capture = w.capture
        with patch.object(w,"capture", side_effect=[capture([dict(providers={})]),ConnectionError()]):
            with self.assertRaises(ConnectionError):
                sb.move(self.state)
        self.state = sb.load()
        self.assertEqual(self.state["moved"],1)
        original = self.state["jobs"][0]
        sb.move(self.state)
        self.assertEqual(self.state["jobs"][0], original)
        self.assertEqual(len(self.state["jobs"]),2)
        self.assertEqual(self.calls,[])
        index = self.index()
        next(iter(index.values()))[0]["IndexNumber"] = 2
        with patch.object(w,"lookup_index",return_value=index):
            sb.execute(self.state)
        self.assertEqual(self.state["verified"],1)
        self.assertTrue(self.state["issues"])
        self.assertTrue((b.ROOT/"Serie"/"One"/"old").exists())
        with patch.object(w,"lookup_index",return_value=self.index()):
            sb.execute(self.state)
        self.assertEqual(self.state["phase"], "finished")
        self.assertEqual(len(self.state["removed"]),2)
        posts = [call for call in self.calls if call[1] == "POST" and call[0].endswith("/Refresh?Recursive=true")]
        self.assertEqual(len(posts), 2)
        self.assertTrue((b.STATE/"series-summary-test.json").is_file())

    def test_refresh_resume_skips_already_refreshed_scopes(self):
        state = sb.preview()
        for group in state["groups"]:
            group["job"] = "job-" + group["scope"]
        state.update(phase="refresh", run="retry")
        attempt = {"fail": True}

        def flaky(path, method="GET"):
            self.calls.append((path, method))
            if method == "POST" and path.endswith("/Two/Refresh?Recursive=true") and attempt["fail"]:
                attempt["fail"] = False
                raise ConnectionError("temporary")
            return [{"Locations": [str(b.ROOT/"Serie")], "ItemId": "library"}]

        with patch.object(b, "api", side_effect=flaky), patch.object(sb, "verify", return_value=None):
            with self.assertRaises(ConnectionError):
                sb.execute(state)
            self.assertEqual(state.get("refreshedScopes"), ["One"])
            sb.execute(state)

        self.assertEqual(
            self.calls.count(("/Items/One/Refresh?Recursive=true", "POST")),
            1,
            "La série déjà indexée ne doit pas être redemandée après reprise",
        )
        self.assertEqual(state["phase"], "verifying")
        self.assertNotIn("refreshedScopes", state)

    def test_changed_selection(self):
        Path(self.eps["One"][0]["Path"]).write_bytes(b"replacement")
        with self.assertRaises(RuntimeError):
            sb.move(self.state)
        self.assertEqual(self.state["jobs"], [])
