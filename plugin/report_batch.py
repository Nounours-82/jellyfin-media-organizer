"""Server-side report selections. Clients send only pairs of opaque IDs."""
import json
import re
import time
import uuid
from collections import Counter
from functools import cached_property
from pathlib import Path

import batches as b
import maintenance as m
import workflows as w


def pixels(f):
    return f["profile"].get("height",0)*f["profile"].get("width",0)


class Plan:
    def __init__(self):
        self.report = m.latest_report()
        self.hidden = m.ignored()
        self.rows = {r["reviewId"]: r for r in self.report["review"] if r.get("reviewId")}
        b.require(not self.report["errors"], "Analyse incomplète")

    @cached_property
    def index(self):
        return b.catalog()

    @cached_property
    def copies(self):
        return {r["source"]: r for r in b.copies(self.index)}

    def group(self, key):
        b.require(key not in self.hidden, "Signalement ignoré")
        paths,digest = m.comparison(key,self.report)
        if not digest:
            return self.versions(key,paths)
        trailers = all(p.parent.name.lower()=="trailers" for p in paths)
        files = []
        for path in paths:
            f = dict(path=str(path), size=path.stat().st_size, technical="Contenu identique · SHA-256")
            files.append(f)
            if trailers:
                f["choice"] = b.identity(str(path))
            else:
                r = self.copies.get(str(path))
                if r and not r["reason"] and r["digest"]==digest and Path(r["keep"]) in paths:
                    f["choice"] = r["id"]
                else:
                    f["reason"] = (r or {}).get("reason") or "Copie protégée"
        return dict(kind="trailer" if trailers else "duplicate", files=files)

    def versions(self,key,paths):
        base = paths[0].parent
        b.require(base.parent==b.ROOT and base.name in b.LIBS and all(p.parent==base for p in paths),
                  "Bibliothèques différentes")
        def tmdb(item):
            return str((item.get("ProviderIds") or {}).get("Tmdb") or "")
        refs = {tmdb(self.index.get(str(p),({},None))[0]) for p in paths}
        confirmed = len(refs)==1 and next(iter(refs)).isdecimal()
        candidates = list(paths)
        if confirmed:
            for name,(item,_) in self.index.items():
                p = Path(name)
                if (p.parent.parent==base and tmdb(item) in refs and p.suffix.lower() in b.org.VIDEO_EXTENSIONS
                        and not p.parent.name.startswith((".","@","#")) and p.is_file() and p.resolve()==p):
                    candidates.append(p)
        files = []
        for p in candidates:
            item,reason = self.index.get(str(p),({},"Non indexé"))
            profile = {}
            mark = b.stamp(p)
            info = w.technical(p,profile)
            b.require(mark==b.stamp(p),"Fichier modifié pendant la comparaison")
            f = dict(path=str(p),technical=info,size=mark[2],profile=profile,stamp=mark,
                     item=item.get("Id"),providers=item.get("ProviderIds") or {},linked=item.get("_collection",False),
                     label=item.get("Name") or p.name,library=base.name,classified=p not in paths)
            if (not confirmed or not f["item"] or item.get("LockData") or item.get("LockedFields")
                    or item.get("_multiple") or item.get("_playlist") or len(item.get("MediaSources",[]))!=1
                    or reason=="Comptes non vérifiables"):
                f["reason"] = "Identité, source ou droits à vérifier dans Jellyfin"
            elif reason and reason!="Coffret ou liste de lecture":
                f["protected"] = reason
            files.append(f)
        files.sort(key=lambda f:(pixels(f),f["classified"]),reverse=True)
        refs = [i for i,f in enumerate(files) if not f.get("reason") and f["profile"].get("audio")]
        if not refs:
            return dict(kind="versions",files=files,reason="Aucune version de référence vérifiable. Contrôlez les identifiants TMDb et les pistes.")
        siblings = list(base.iterdir())
        proposals = [self.proposal(key,[dict(f) for f in files],i,siblings) for i in refs]
        return dict(proposals[0],alternatives=proposals[1:])

    @staticmethod
    def proposal(key,files,index,siblings):
        result = dict(kind="versions",files=files)
        keep = files[index]
        keep["keep"] = True
        high = keep["profile"]
        for f in files:
            if f is keep or f.get("reason"):
                continue
            low = f["profile"]
            warnings = []
            if f["classified"] or f.get("protected"):
                f["reason"] = f.get("protected") or "Version déjà classée · conservée"
            elif f["item"]==keep["item"] or any(f["providers"].get(k) and keep["providers"].get(k)
                    and f["providers"][k]!=keep["providers"][k] for k in ("Imdb","Tvdb")):
                f["reason"] = "Fiches liées ou identifiants incompatibles"
            elif low and abs(high["duration"]-low["duration"])>30:
                f["reason"] = "Durées différentes de plus de 30 secondes"
            elif any(x.stem.casefold()==Path(f["path"]).stem.casefold() and
                     x.suffix.lower() in (".srt",".ass",".vtt",".ssa",".sub",".idx",".nfo") for x in siblings):
                f["reason"] = "Sous-titres ou fiche externe à préserver"
            else:
                if not low or not low.get("audio"):
                    warnings.append("Durée ou pistes inconnues · vérifier la vidéo avant de choisir")
                else:
                    if (pixels(keep)<1.5*pixels(f) or high["width"]<low["width"] or high["height"]<low["height"]):
                        warnings.append("Résolutions proches ou formats différents")
                    if high["audio"]!=low["audio"] or any(t[0] in ("?","und") for t in low["audio"]):
                        warnings.append("Pistes audio différentes ou non identifiées")
                    if Counter(low["subs"])-Counter(high["subs"]) or set(low["subs"]) & {"?","und"}:
                        warnings.append("Sous-titres supplémentaires ou non identifiés")
                    if high["transfer"]!=low["transfer"]:
                        warnings.append("Rendu HDR différent ou non identifié")
                f["warnings"] = warnings
                f["choice"] = b.identity([key,keep,f])
        return result


def quality_row(keep,other):
    a,c = w.snapshot([keep,other])
    b.require(set(c["groups"])<=set(a["groups"]),"Le coffret doit contenir la version conservée")
    b.require(all(not w.useful(v) or v==a["users"].get(uid) for uid,v in c["users"].items()),
              "Historique distinct à préserver")
    src = Path(other["path"])
    # Sidecars may be shared by multiple extensions. Leave them in the library.
    return dict(other,source=str(src),files=[[src.name,other["stamp"]]],backup=c,
                keep=keep["path"],keepStamp=keep["stamp"])


def handle(action,ids):
    preview = action=="reportChoices"
    b.require(0<len(ids)<=(500 if preview else 1000) and (preview or len(ids)%2==0)
              and all(re.fullmatch("[a-f0-9]{64}",i) for i in ids),"Sélection invalide")
    plan = Plan()
    if preview:
        groups = {}
        for key in dict.fromkeys(ids):
            try:
                groups[key] = plan.group(key)
            except (OSError,RuntimeError) as err:
                groups[key] = dict(files=[],reason=str(err))
        return dict(groups=groups)
    b.idle()
    jobs = [json.loads(p.read_text()) for p in b.STATE.glob("lot-*.json")]
    b.require(not any(j["state"] in ("pending","moving","restoring","returning","isolating") for j in jobs),
              "Terminez le lot précédent dans le journal")
    selected = {}
    for key,choice in zip(ids[::2],ids[1::2]):
        b.require(key in plan.rows and key not in plan.hidden,"Sélection périmée")
        selected.setdefault(key,[]).append(choice)
    singles, trailers, videos, keepers = [], [], [], set()
    for key,choices in selected.items():
        if len(choices)==1 and plan.rows[key].get("maintenanceId")==choices[0]:
            singles.append(choices[0])
            continue
        group = plan.group(key)
        if group["kind"]=="versions":
            options = [group]+group.get("alternatives",[])
            group = next((g for g in options if set(choices) <= {f.get("choice") for f in g["files"]}),None)
            b.require(group,"Choix incompatibles ou périmés")
        files = group["files"]
        chosen = [f for f in files if f.get("choice") in choices]
        b.require(len(chosen)==len(choices)<len(files),"Choix modifié ou dernière copie")
        keepers.update(f["path"] for f in files if f not in chosen)
        if group["kind"]=="versions":
            keep = next(f for f in files if f.get("keep"))
            videos.extend(("prefer",quality_row(keep,f)) for f in chosen)
        else:
            b.require(len(chosen)==1,"Choisissez une seule copie par groupe")
            if group["kind"]=="trailer":
                paths,digest = m.comparison(key,plan.report)
                trailers.append((key,paths,digest,m.trailer_entries(paths,digest,choices[0])))
            else:
                videos.append(("isolate",plan.copies[chosen[0]["path"]]))
    entries = []
    if singles:
        _,valid = m.inventory()
        b.require(all(i in valid for i in singles),"Fichier modifié · actualisez")
        entries = [(str(valid[i][0]),valid[i][1]) for i in singles]
    moved = [x for x,_ in entries]+[x for _,_,_,group in trailers for x,_ in group]
    moved.extend(str(Path(r["source"]).parent/name) for _,r in videos for name,_ in r["files"])
    b.require(len(set(moved))==len(moved) and not keepers.intersection(moved),"Conflit entre groupes")
    total = len(ids)//2
    done = 0
    refresh = []
    status = ""
    progress = b.progress
    def aggregate(phase,*args,**kwargs):
        if phase=="isolateMedia" and done<len(entries):
            progress("reportBatch",args[0],total)
        if phase=="reportBatch":
            progress(phase,*args,**kwargs)
    b.progress = aggregate
    try:
        b.idle()
        b.progress("reportBatch",done,total)
        if entries:
            job = dict(id=uuid.uuid4().hex,entries=entries,archive=False,date=time.time())
            m.guarded_move(job,singles)
            done += len(entries)
            b.progress("reportBatch",done,total)
        for key,paths,digest,group in trailers:
            b.idle()
            b.require(m.group_id(paths,digest)==key,"Bande-annonce modifiée")
            m.move(dict(id=uuid.uuid4().hex,entries=group,archive=False,date=time.time()))
            done += 1
            b.progress("reportBatch",done,total)
        for op,row in videos:
            b.quarantine(op,[],jobs,prepared=row)
            refresh.append(dict(library=Path(row["source"]).relative_to(b.ROOT).parts[0]))
            done += 1
            b.progress("reportBatch",done,total)
    except Exception as err:
        raise RuntimeError(f"{done}/{total} traités · vérifiez les restaurations et le journal. {err}") from err
    finally:
        b.progress = progress
        if refresh:
            status = b.refresh(dict(rows=refresh))
    result = dict(message=f"{done}/{total} éléments isolés. "+(status if refresh else ""))
    try:
        result["name"] = m.publish()
    except Exception as err:
        result["message"] += " · Actualisez le rapport. "+str(err)
    return result
