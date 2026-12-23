import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import batches as b


class BatchTests(unittest.TestCase):
    def test_activity_notice(self):
        sessions=[{"NowPlayingItem":{"Name":"privé"}}]
        tasks=[dict(Name="Analyser la médiathèque",State="Running",CurrentProgressPercentage=51.168),
               dict(Name="En veille",State="Idle"),dict(Name="Sauvegarde",State="Running")]
        with patch.object(b,"api",side_effect=[sessions,tasks]):
            self.assertEqual(b.blockers(),["Lecture ou transcodage en cours",
                                            "Analyser la médiathèque · 51,17 %","Sauvegarde"])
        with patch.object(b,"api",side_effect=[[],[]]):
            self.assertEqual(b.blockers(),[])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        config = patch.multiple(b, ROOT=root, STATE=root/"state", QUARANTINE=root/".isolated",
                                idle=lambda: None, refresh=lambda job: "ok")
        config.start()
        self.addCleanup(config.stop)
        (b.STATE/"reports").mkdir(parents=True)
        for lib in b.LIBS:
            (root/lib).mkdir()
        self.p = root/"Films"/"X.mkv"
        self.p.write_bytes(b"test")
        self.p.with_suffix(".trickplay").mkdir()
        self.item = dict(Id="x", Name="Exemple", ProductionYear=2008, ProviderIds={"Tmdb":"123"})
        self.index = {str(self.p):(self.item, "")}
        self.rows = b.build(self.index)

    def test_progress(self):
        with patch.object(b, "progress") as event:
            job = b.execute(self.rows)
            moves = [c.args for c in event.call_args_list if c.args[0]=="move"]
            self.assertEqual([c[1] for c in moves], [0,1,2])
            self.assertEqual(moves[-1], ("move",2,2,"Exemple (2008)",1,1))
            b.restore(job)
            self.assertEqual(event.call_args.args[:3], ("restore",2,2))

    def test_missing_and_conflicting_metadata(self):
        job = b.execute(self.rows)
        path = str(Path(self.rows[0]["target"])/self.p.name)
        with self.assertRaisesRegex(RuntimeError, "0/1 fiches confirmées.*") as error:
            b.verify(job, {path: ({"ProviderIds":{}}, "")})
        self.assertIn("en attente", str(error.exception))
        self.assertNotIn("Identifiants différents", str(error.exception))
        with self.assertRaisesRegex(RuntimeError, "Tmdb attendu 123, reçu 456"):
            b.verify(job, {path: ({"ProviderIds":{"Tmdb":"456"}}, "")})
        self.assertEqual(job["state"], "pending")

    def test_roundtrip(self):
        job = b.execute(self.rows)
        target = Path(self.rows[0]["target"])/self.p.name
        b.verify(job, {str(target):(self.item, "")})
        self.assertEqual(job["state"], "verified")
        b.restore(job)
        self.assertEqual(self.p.read_bytes(), b"test")
        self.assertTrue(self.p.with_suffix(".trickplay").is_dir())
        self.assertFalse(target.parent.exists())

    def test_late_collision_undo(self):
        job = b.execute(self.rows)
        self.p.write_bytes(b"new")
        with self.assertRaises(RuntimeError):
            b.restore(job)
        self.assertEqual(self.p.read_bytes(), b"new")

    def test_stale_selection(self):
        self.p.write_bytes(b"changed")
        with patch.object(b,"catalog",return_value=self.index), self.assertRaises(RuntimeError):
            b.handle("apply",[self.rows[0]["id"]])
        self.assertTrue(self.p.exists())

    def test_protected(self):
        self.index[str(self.p)] = (self.item,"Historique")
        self.assertEqual(b.build(self.index)[0]["reason"], "Historique")

    def test_franchise_subtitle(self):
        film = self.p.with_name("James Bond - 2012 - Skyfall MULTI.mkv")
        self.p.rename(film)
        item = dict(self.item, Name="James Bond 50th Anniversary Gala Concert", ProductionYear=2012)
        self.assertIn("Saga", b.build({str(film):(item, "")})[0]["reason"])

    def test_partial(self):
        original = b.relocate
        def fail(a, dest, sig):
            if a == self.p:
                raise OSError("interruption")
            original(a,dest,sig)
        with patch.object(b, "relocate", fail), self.assertRaises(OSError):
            b.execute(self.rows)
        self.assertEqual(b.build(self.index), self.rows)

    def test_quarantine(self):
        other = b.ROOT/"Animé"/"Y.mkv"
        other.write_bytes(b"test")
        g = dict(paths=[str(self.p),str(other)],sha256=hashlib.sha256(b"test").hexdigest(),bytes_each=4)
        (b.STATE/"reports"/"cleanup-1.json").write_text(json.dumps({"duplicates":[g]}))
        with patch.object(b, "catalog", return_value=self.index):
            row, = [r for r in b.copies(self.index) if not r["reason"]]
            b.handle("isolate",[row["id"]])
            self.assertFalse(self.p.exists())
            job = b.handle("history",[])["jobs"][0]
            with self.assertRaises(RuntimeError):
                b.handle("purge",[job["id"]])
            b.handle("restore",[job["id"]])
            self.assertTrue(self.p.with_suffix(".trickplay").is_dir())
            self.assertEqual(self.p.read_bytes(),other.read_bytes())
            b.handle("isolate",[row["id"]])
            latest = b.handle("history",[])["jobs"][0]
            with patch.object(b.time,"time",return_value=latest["date"]+b.RETENTION+1):
                other.write_bytes(b"changed")
                with self.assertRaises(RuntimeError):
                    b.handle("purge",[latest["id"]])
                other.write_bytes(b"test")
                b.handle("purge",[latest["id"]])
                self.assertEqual(other.read_bytes(), b"test")
                self.assertFalse((b.QUARANTINE/latest["id"]/self.p.name).exists())
                self.assertTrue((b.QUARANTINE/latest["id"]/"X.trickplay").is_dir())

    def test_api_roundtrip(self):
        import workflows as w
        with patch.object(b, "catalog", return_value=self.index), patch.object(w,"accounts",return_value=["admin"]), patch.object(b,"api",return_value=dict(self.item,Path=str(self.p))):
            row=b.handle("plan",[])["rows"][0]
            target=b.destination(row)
            selection = [row["id"]]
            b.handle("apply", selection)
            self.assertTrue(target.with_suffix(".nfo").exists())
            self.assertTrue(target.with_suffix(".trickplay").is_dir())
            job = b.handle("history",[])["jobs"][0]
            with self.assertRaises(RuntimeError):
                b.handle("apply", selection)
            self.index.clear()
            self.index[str(target)] = (self.item, "")
            b.handle("verify",[job["id"]])
            self.index[str(target)] = (self.item, "Favori")
            with self.assertRaises(RuntimeError):
                b.handle("undo",[job["id"]])
            self.index[str(target)] = (self.item, "")
            b.handle("undo",[job["id"]])
            self.assertTrue(self.p.is_file())

    def test_no_overwrite(self):
        target = self.p.with_name("taken")
        target.write_bytes(b"keep")
        with self.assertRaises(RuntimeError):
            b.relocate(self.p,target,b.stamp(self.p))
        self.assertEqual(target.read_bytes(),b"keep")
