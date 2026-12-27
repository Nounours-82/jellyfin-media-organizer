import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import batches as b
import workflows as w


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        self.start(patch.multiple(b, ROOT=root, STATE=root/"state", idle=lambda:None,
                                  refresh=lambda job:"ok"))
        for folder in (*b.LIBS,"Serie","state"):
            (root/folder).mkdir()
        self.base=root/"Serie"/"Serie exemple"
        self.base.mkdir()
        self.show={"name":"Test","path":str(self.base),"id":"abc","providers":{"Tmdb":"456"}}
        self.eps=[]
        for n,tag in enumerate(["S01E01","1x02","S0103"],1):
            p=self.base/("Test."+tag+".mkv")
            p.write_bytes(b"fiction")
            p.with_suffix(".fr.srt").touch()
            self.eps.append(dict(Path=str(p),Name="Episode",Id=str(n),SeriesId="abc",IndexNumber=n,
                                 ParentIndexNumber=1,ProviderIds={"Tvdb":str(n)}))
        self.start(patch.object(w,"shows",return_value=[self.show]))
        self.start(patch.object(w,"episodes",return_value=self.eps))

    def start(self,p):
        self.addCleanup(p.stop)
        return p.start()

    def test_release_codec_is_not_a_double_episode(self):
        self.assertFalse(w.MULTI_EP.search("Shameless.US.S06E01.MULTI.1080p.BluRay.x265-5.1-Papaya"))
        self.assertTrue(w.MULTI_EP.search("NCIS.LA.S03E23E24.FRENCH.DVDRip"))
        self.assertTrue(w.MULTI_EP.search("Show.1x12-1x13"))
        self.assertFalse(w.MULTI_EP.search("Snowpiercer.S01E01.MULTi.1080p.WEB.x264-FW"))

    def test_empty_episode_directories(self):
        import cleanup_series
        nested = self.base/"old"/"nested"
        nested.mkdir(parents=True)
        for ep in self.eps:
            p = Path(ep["Path"])
            ep["Path"] = str(p.rename(nested/p.name))
        extra = nested.parent/".keep"
        extra.touch()
        rows = w.season_plan("abc")
        job = b.execute(rows, [])
        job["state"] = "verified"
        b.save(job)
        state = dict(phase="finished", jobs=[job["id"]])
        self.assertEqual(cleanup_series.cleanup(state), [str(nested)])
        self.assertTrue(extra.exists())
        self.assertTrue(self.base.is_dir())
        b.restore(job)
        self.assertEqual(len(list(nested.glob("*.mkv"))), 3)

    def test_existing_season_roundtrip(self):
        season=self.base/"Saison 01"
        season.mkdir()
        old=season/"original.txt"
        old.write_text("test")
        rows=w.season_plan("abc")
        self.assertEqual(len([r for r in rows if not r["reason"]]),3)
        job=b.execute(rows,[])
        self.assertEqual(len(list(season.glob("*.mkv"))),3)
        self.assertEqual(len(list(season.glob("*.srt"))),3)
        b.restore(job)
        self.assertEqual(list(season.iterdir()),[old])
        self.assertEqual(len(list(self.base.glob("*.mkv"))),3)

    def test_new_season_and_identity(self):
        rows=w.season_plan("abc")
        job=b.execute(rows,[])
        for item in self.eps:
            item["Path"]=str(b.destination(next(r for r in rows if r["item"]==item["Id"])))
        w.resolve(job)
        for field in ("SeriesId","ParentIndexNumber","IndexNumber"):
            value=self.eps[0].pop(field)
            with self.assertRaisesRegex(RuntimeError,"^En attente · Indexation incomplète pour 1/3"):
                w.resolve(job)
            self.eps[0][field]=value
        self.eps[0]["IndexNumber"]=42
        with self.assertRaisesRegex(RuntimeError,"Identité différente"):
            w.resolve(job)
        b.restore(job)
        self.assertFalse((self.base/"Saison 01").exists())

    def test_episode_numbering_is_enough_when_provider_id_is_missing(self):
        rows=w.season_plan("abc")
        job=b.execute(rows,[])
        for item in self.eps:
            item["Path"]=str(b.destination(next(r for r in rows if r["item"]==item["Id"])))
        self.eps[2]["ProviderIds"]={}
        w.resolve(job)
        b.restore(job)

    def test_episode_conflict(self):
        self.eps[0]["IndexNumber"]=7
        self.assertTrue(any("Numérotation" in r["reason"] for r in w.season_plan("abc")))

    def test_user_roundtrip(self):
        history={"PlaybackPositionTicks":0,"PlayCount":0,"Played":False,"IsFavorite":False}
        self.start(patch.object(w,"userdata",side_effect=lambda *a:history.copy()))
        write=self.start(patch.object(w,"post",side_effect=lambda url,body:history.update(body)))
        old=dict(history,PlaybackPositionTicks=34500,IsFavorite=True,PlayCount=3)
        w.restore_user("video","user",old)
        w.restore_user("video","user",old)
        self.assertEqual(write.call_count,1)
        history["PlaybackPositionTicks"]=67800
        with self.assertRaises(RuntimeError):
            w.restore_user("video","user",old)
        self.assertEqual(history["PlaybackPositionTicks"],67800)

    def test_collection_recovery(self):
        self.start(patch.object(w,"groups",side_effect=[{},{"new":"Coffret"}]))
        self.start(patch.object(b,"items",return_value=[]))
        create=self.start(patch.object(w,"post",return_value={"Id":"new"}))
        w.restore_groups("item",{"old":"Coffret"},"user")
        self.assertIn("ids=item",create.call_args.args[0])

    def test_pending_until_identity_and_sync(self):
        rows=w.season_plan("abc")
        data=[{"users":{"u":{}},"groups":{}} for _ in rows]
        job=b.execute(rows,data)
        self.start(patch.object(w,"accounts",return_value=["u"]))
        sync=self.start(patch.object(w,"restore_user"))
        with self.assertRaises(RuntimeError):
            w.finish(job,"verify")
        sync.assert_not_called()
        for item in self.eps:
            item["Path"]=str(b.destination(next(r for r in rows if r["item"]==item["Id"])))
        w.finish(job,"verify")
        self.assertEqual(sync.call_count,3)
        self.assertEqual(job["state"],"verified")
        self.start(patch.object(w,"snapshot",return_value=data))
        w.finish(job,"undo")
        self.assertEqual(job["state"],"returning")
        for item in self.eps:
            item["Path"]=next(r["source"] for r in rows if r["item"]==item["Id"])
        w.finish(job,"verify")
        self.assertEqual(job["state"],"restored")

    def test_anime_no_guessing(self):
        p=b.ROOT/"Animé"/"S01E01.mkv"
        p.write_bytes(b"test")
        self.start(patch.object(b,"items",return_value=[dict(Path=str(p),Id="episode")]))
        self.assertIn("Choisir",w.season_plan("anime")[0]["reason"])
        self.start(patch.object(w,"lookup",return_value=[{"providers":{"Tmdb":"456"},
                                                           "name":"Test","year":2001}]))
        self.start(patch.object(b,"api",return_value=[]))
        w.assign("anime","456")
        self.assertIn("désactivée",w.season_plan("anime")[0]["reason"])
        self.assertTrue(p.exists())

    def test_modified_source_blocks_apply(self):
        rows=w.season_plan("abc")
        Path(rows[0]["source"]).write_bytes(b"edited")
        with self.assertRaisesRegex(RuntimeError,"Sélection modifiée"):
            w.handle("migrate",["episodes","abc",rows[0]["id"]],[])

    def test_versions_recognized_from_tmdb_despite_unrelated_names(self):
        index={}
        for n,name in enumerate(("Titre original.mkv","Autre titre.2015.1080p.mkv")):
            p=b.ROOT/"Films"/name
            p.write_bytes(b"test")
            index[str(p)]=(dict(Name="Film",ProductionYear=2015,Id=str(n),
                                ProviderIds={"Tmdb":"123"},MediaSources=[{}]),"")
        self.start(patch.object(b,"catalog",return_value=index))
        self.start(patch.object(w,"technical",side_effect=["1920 × 804","3840 × 2160"]))
        self.assertFalse(w.film_plan("advanced"))
        versions=w.film_plan("versions")
        self.assertEqual(len(versions),2)
        self.assertFalse(any(r["reason"] for r in versions))
        self.assertNotEqual(versions[0]["target"],versions[1]["target"])

    def test_assign_returns_updated_plan(self):
        film=b.ROOT/"Films"/"Original.mkv"
        film.write_bytes(b"test")
        key=w.choice_key(film)
        item=dict(Name="Original",ProductionYear=2008,Id="movie",ProviderIds={"Tmdb":"123"},
                  MediaSources=[{}],Path=str(film))
        self.start(patch.object(b,"catalog",return_value={str(film):(item,"")}))
        self.start(patch.object(w,"lookup",return_value=[dict(name="Corrigé",year=2009,providers={"Tmdb":"456"})]))
        with self.assertRaises(RuntimeError):
            w.handle("assign",[key,"456","anime"],[])
        result=w.handle("assign",[key,"456","advanced"],[])
        self.assertEqual(result["rows"][0]["providers"]["Tmdb"],"456")
        self.assertEqual(result["rows"][0]["filename"],"Corrigé (2009).mkv")
        self.assertEqual(film.read_bytes(),b"test")

    def test_quality_comparison_and_rollback(self):
        self.start(patch.object(b,"QUARANTINE",b.ROOT/".quality"))
        rows=[]
        for width in (1920,3840):
            p=b.ROOT/"Films"/f"Film-{width}.mkv"
            p.write_bytes(str(width).encode())
            poster=p.with_name(p.stem+"-poster.jpg")
            poster.write_bytes(b"poster")
            rows.append(dict(source=str(p),library="Films",reason="",id=str(width),item=str(width),
                             files=[[poster.name,b.stamp(poster)],[p.name,b.stamp(p)]],
                             label="Film (2015)",providers={"Tmdb":"123"},
                             profile=dict(width=width,height=width*9//16,duration=7000,transfer="?",
                                          audio=[("fre",6,"ac3")],subs=["eng"] if width==1920 else [])))
        self.start(patch.object(w,"film_plan",return_value=rows))
        low,high=rows
        data=[dict(groups={"a":"Saga"},users={"u":{}}) for _ in rows]
        self.start(patch.object(w,"snapshot",return_value=data))
        pair=w.quality_plan()[0]
        self.assertEqual(pair["versions"][0],high)
        self.assertIn("Sous-titres",pair["warnings"][0])
        token=[pair["id"]]
        low["profile"]["duration"]+=40
        with self.assertRaises(RuntimeError):
            b.handle("prefer",token)
        low["profile"]["duration"]-=40
        low["profile"]["audio"].append(("ita",2,"aac"))
        self.assertNotIn("id",w.quality_plan()[0])
        low["profile"]["audio"].pop()
        data[1]["users"]["u"]={"Played":True}
        with self.assertRaisesRegex(RuntimeError,"Historique"):
            b.handle("prefer",token)
        data[1]["users"]["u"]={}
        data[1]["groups"]["x"]="Autre"
        with self.assertRaisesRegex(RuntimeError,"coffret"):
            b.handle("prefer",token)
        del data[1]["groups"]["x"]
        b.handle("prefer",token)
        self.assertTrue(Path(high["source"]).exists())
        self.assertFalse(Path(low["source"]).exists())
        job=b.handle("history",[])["jobs"][0]
        self.assertEqual(job["kind"],"quality")
        with self.assertRaises(RuntimeError):
            b.handle("purge",[job["id"]])
        b.handle("restore",[job["id"]])
        self.assertEqual(Path(low["source"]).read_bytes(),b"1920")
        self.assertTrue((b.ROOT/"Films"/"Film-1920-poster.jpg").exists())
        b.handle("prefer",token)
        jid=b.handle("history",[])["jobs"][0]["id"]
        retained=Path(high["source"])
        isolated=b.QUARANTINE/jid/Path(low["source"]).name
        item=dict(Path=str(retained),ProviderIds={"Tmdb":"123"})
        self.start(patch.object(b,"items",return_value=[item]))
        def probe(path,profile):
            profile.update((high if path==retained else low)["profile"])
            return str(profile["width"])
        self.start(patch.object(w,"technical",side_effect=probe))
        preview=b.handle("reviewVersion",[jid])
        self.assertEqual(preview["keep"],str(retained))
        self.assertEqual(preview["remove"],isolated.name)
        with self.assertRaises(RuntimeError):
            b.handle("discardVersion",[jid])
        with self.assertRaises(RuntimeError):
            b.handle("discardVersion",[jid,"0"*64])
        item["ProviderIds"]["Tmdb"]="999"
        with self.assertRaises(RuntimeError):
            b.handle("discardVersion",[jid,preview["token"]])
        item["ProviderIds"]["Tmdb"]="123"
        moved=retained.rename(retained.with_name("4k.mkv"))
        with self.assertRaises(RuntimeError):
            b.handle("discardVersion",[jid,preview["token"]])
        item["Path"]=str(moved)
        retained=moved
        with self.assertRaises(RuntimeError):
            b.handle("discardVersion",[jid,preview["token"]])
        self.assertTrue(isolated.exists())
        new=b.handle("reviewVersion",[jid])
        with patch.object(b,"idle",side_effect=RuntimeError("Lecture")):
            with self.assertRaises(RuntimeError):
                b.handle("discardVersion",[jid,new["token"]])
        self.assertTrue(isolated.exists())
        b.handle("discardVersion",[jid,new["token"]])
        self.assertFalse(isolated.exists())
        self.assertEqual(retained.read_bytes(),b"3840")
        self.assertTrue((isolated.parent/"Film-1920-poster.jpg").exists())
        with self.assertRaises(RuntimeError):
            b.handle("discardVersion",[jid,new["token"]])

    def test_movie_history_and_collection(self):
        p=b.ROOT/"Films"/"Film (2008).mkv"
        p.write_bytes(b"test")
        item=dict(Name="Film",ProductionYear=2008,Id="movie",ProviderIds={"Tmdb":"123"},
                  MediaSources=[{}],_collection=True)
        self.start(patch.object(b,"catalog",return_value={str(p):(item,"Historique, note ou favori")}))
        rows=w.film_plan("advanced")
        self.assertFalse(rows[0]["reason"])
        self.start(patch.object(b,"items",return_value=[]))
        self.start(patch.object(w,"accounts",return_value=["u"]))
        self.start(patch.object(w,"userdata",return_value={"Played":True,"IsFavorite":True}))
        self.start(patch.object(w,"groups",return_value={"g":"Coffret"}))
        data=w.snapshot(rows)
        self.assertTrue(data[0]["users"]["u"]["IsFavorite"])
        self.assertEqual(data[0]["groups"],{"g":"Coffret"})
        self.assertNotIn("users",rows[0])
        choice={"name":"Film","year":2008,"providers":{"Tmdb":"123"}}
        self.start(patch.object(w,"mappings",return_value={w.choice_key(p):choice}))
        confirmed=w.film_plan("advanced")
        self.assertFalse(confirmed[0]["reason"])
        self.assertFalse(confirmed[0]["manual"])
        self.assertEqual(w.snapshot(confirmed)[0]["groups"],{"g":"Coffret"})
        choice["providers"]["Tmdb"]="456"
        self.assertIn("coffret",w.film_plan("advanced")[0]["reason"])

    def test_local_episode_metadata_and_undo(self):
        from xml.etree import ElementTree as xml
        rows=w.season_plan("abc")
        self.start(patch.object(w,"accounts",return_value=["admin"]))
        def read(path):
            return dict(next(e for e in self.eps if path.startswith("/Items/"+e["Id"]+"?")),
                        Overview="A & B <test>",UserData={"Played":True})
        self.start(patch.object(b,"api",side_effect=read))
        data=w.capture(rows)
        job=b.execute(rows,[],data)
        for r in rows:
            p=b.destination(r)
            self.assertTrue(p.with_suffix(".fr.srt").exists())
            nfo=xml.parse(p.with_suffix(".nfo"))
            self.assertEqual(nfo.findtext("plot"),"A & B <test>")
            self.assertEqual(nfo.findtext("episode"),str(r["number"]))
            self.assertIsNone(nfo.find("UserData"))
        b.restore(job)
        self.assertFalse(list(self.base.rglob("*.nfo")))
        for e in self.eps:
            self.assertTrue(Path(e["Path"]).exists())

    def test_recover_only_empty_matching_movie(self):
        target=b.ROOT/"Films"/"Film (2001) [tmdbid-1]"
        target.mkdir()
        video=target/"Film (2001).mkv"
        nfo=video.with_suffix(".nfo")
        nfo.write_text("test")
        m=dict(Name="Film",ProductionYear=2001,ProviderIds={"Tmdb":"1","Imdb":"tt123"},
               nfo="test",Overview="Synopsis")
        row=dict(source=str(target.parent/video.name),target=str(target),providers=m["ProviderIds"])
        job=dict(id="demo",state="pending",rows=[row],metadata=[m],generated={str(nfo):b.stamp(nfo)})
        dto=dict(Name=target.name,ProviderIds={"Tmdb":"1"},Path=str(video),Type="Movie",Etag="a",Id="x")
        self.start(patch.object(w,"accounts",return_value=["admin"]))
        self.start(patch.object(w,"lookup_index",return_value={str(video):[dto]}))
        self.start(patch.object(b,"api",side_effect=lambda url:dict(dto)))
        write=self.start(patch.object(w,"post"))
        for field,value in (("LockData",True),("Overview","Manuel"),("ProductionYear",1999)):
            dto[field]=value
            w.recover_missing(job)
            del dto[field]
        dto["ProviderIds"]["Tmdb"]="2"
        w.recover_missing(job)
        write.assert_not_called()
        dto["ProviderIds"]["Tmdb"]="1"
        w.recover_missing(job)
        write.assert_called_once()
        self.assertEqual(write.call_args.args[1]["Overview"],"Synopsis")
        self.assertNotIn("Overview",job["beforeRecovery"]["x"])

    def test_rename_movie_keep_user_nfo(self):
        base=b.ROOT/"Films"
        p=base/"Example.2008.1080p.mkv"
        p.write_bytes(b"test")
        p.with_suffix(".nfo").write_bytes(b"original")
        p.with_suffix(".fr.forced.srt").write_bytes(b"sub")
        item=dict(Name="Exemple",ProductionYear=2008,Id="movie",ProviderIds={"Tmdb":"123"},
                  MediaSources=[{}],Path=str(p))
        self.start(patch.object(b,"catalog",return_value={str(p):(item,"")}))
        self.start(patch.object(w,"accounts",return_value=["admin"]))
        self.start(patch.object(b,"api",return_value=item))
        rows=w.film_plan("advanced")
        data=w.capture(rows)
        self.assertNotIn("nfo",data[0])
        job=b.execute(rows,[],data)
        dest=b.destination(rows[0])
        self.assertEqual(dest.name,"Exemple (2008).mkv")
        self.assertEqual(dest.with_suffix(".fr.forced.srt").read_bytes(),b"sub")
        self.assertEqual(dest.with_suffix(".nfo").read_bytes(),b"original")
        b.restore(job)
        self.assertEqual(p.with_suffix(".nfo").read_bytes(),b"original")
