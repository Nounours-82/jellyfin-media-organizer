"""Plans contrôlés par Jellyfin, sans chemins fournis par le navigateur."""
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

import batches as b
from batches import org, require

FIELDS = ("Played", "PlayCount", "PlaybackPositionTicks", "IsFavorite", "Rating", "Likes", "LastPlayedDate")
EP = re.compile(r"(?i)(?<![a-z0-9])(?:s(\d{1,2})[ ._-]*e(\d{1,3})|(\d{1,2})x(\d{1,3})|s(\d\d)(\d\d))(?!\d)")
MULTI_EP = re.compile(r"(?i)(?<![a-z0-9])(?:s\d{1,2}[ ._-]*e\d{1,3}(?:[ ._-]*e\d{1,3})+|"
                      r"\d{1,2}x\d{1,3}(?:[ ._-]*(?:x\d{1,3}|\d{1,2}x\d{1,3})))"
                      r"(?![a-z0-9])")


DOUBLE_EP = re.compile(r"(?i)(?<![a-z0-9])s(\d{1,2})[ ._-]*e(\d{1,3})((?:-?e\d{1,3})+)(?![a-z0-9])")


def episode_span(stem):
    """(saison, premier, dernier) pour un épisode simple ou des épisodes consécutifs S01E01E02."""
    first = numbering(stem)
    if not first or len(EP.findall(stem)) != 1:
        return None
    if not MULTI_EP.search(stem):
        return (*first, first[1])
    match = DOUBLE_EP.search(stem)
    if not match:
        return None
    numbers = [int(match[2])] + [int(v) for v in re.findall(r"\d+", match[3])]
    if numbers != list(range(numbers[0], numbers[-1]+1)):
        return None
    return int(match[1]), numbers[0], numbers[-1]


def season_folder(name):
    """Numéro de saison d'un dossier tel que « Saison 1 » ou « Titre S02 »."""
    found = {int(v) for v in re.findall(
        r"(?i)(?:^|[ ._-])(?:saison|season|s)[ ._-]*(\d{1,2})(?=$|[ ._-])", name)}
    return found.pop() if len(found) == 1 else None


def numbering(stem):
    match = EP.search(stem)
    if match:
        return tuple(int(v) for v in match.groups() if v is not None)
    return None


EXTRAS = re.compile(r"(?i)\.trickplay|\.(nfo|jpg|jpeg|png|webp)|"
                    r"-(poster|backdrop|landscape|logo|thumb|fanart)\d*\.(jpg|jpeg|png|webp)|"
                    r"(?:\.[\w-]+)*\.(srt|ass|ssa|sub|idx|vtt)")


def post(path, body=None):
    key = org.jellyfin_api_key()
    client = org.JellyfinApiClient("http://127.0.0.1:8096", key,
                                 auth_strategy=org.JellyfinApiClient.AUTH_AUTHORIZATION_HEADER)
    req = client._build_request(path)
    req.method = "POST"
    if body is not None:
        req.add_header("Content-Type", "application/json")
        req.data = json.dumps(body).encode()
    with urllib.request.urlopen(req, timeout=90) as response:
        return json.loads(response.read() or b"null")


def private_write(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w") as out:
        os.fchmod(out.fileno(), 0o600)
        json.dump(data, out)
        out.flush()
        os.fsync(out.fileno())
    tmp.replace(path)


def mappings():
    path = b.STATE/"identifications.json"
    return json.loads(path.read_text()) if path.exists() else {}


def safe_title(name):
    title = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", name).strip(" .")
    require(title and not title.startswith(("@", "#")), "Titre invalide")
    return title


def lookup(kind, text):
    require(kind in ("Movie", "Series") and 0 < len(text.strip()) <= 100, "Recherche invalide")
    query = {"ProviderIds":{"Tmdb":text}} if text.isdecimal() else {"Name":text.strip()}
    hits = post("/Items/RemoteSearch/"+kind, {"SearchInfo":query, "SearchProviderName":"TheMovieDb",
                                            "IncludeDisabledProviders":True})
    return [dict(name=h["Name"], year=h.get("ProductionYear"), providers=h["ProviderIds"],
                 overview=(h.get("Overview") or "")[:220]) for h in hits
            if h.get("Name") and str(h.get("ProviderIds",{}).get("Tmdb","")).isdecimal()][:12]


def choice_key(p):
    return b.identity([str(p), b.stamp(p)])


def assign(key, tmdb):
    require(tmdb.isdecimal(), "Référence invalide")
    if key != "anime":
        require(any(choice_key(p)==key for lib in b.LIBS
                    if (b.ROOT/lib).is_dir() and not (b.ROOT/lib).is_symlink()
                    for p in (b.ROOT/lib).iterdir()
                    if p.suffix.lower() in org.VIDEO_EXTENSIONS and p.is_file() and not p.is_symlink()
                    and p.stat().st_nlink==1), "Source modifiée")
    hit = next((h for h in lookup("Series" if key=="anime" else "Movie", tmdb)
                if h["providers"]["Tmdb"]==tmdb and h["year"]), None)
    require(hit, "Fiche TMDb introuvable")
    saved = mappings()
    saved[key] = hit
    private_write(b.STATE/"identifications.json", saved)
    return {"message":"Identification enregistrée pour le plan : "+hit["name"]+". Aucun fichier déplacé."}


def shows():
    base = b.ROOT/"Serie"
    return [dict(id=i["Id"],name=i["Name"],path=i["Path"],providers=i.get("ProviderIds") or {},
                 year=i.get("ProductionYear"),locked=bool(i.get("LockData") or i.get("LockedFields")))
            for i in b.items("/Items?Recursive=true&IncludeItemTypes=Series&Fields=Path,ProviderIds,LockedFields&Limit=10000")
            if i.get("Path") and Path(i["Path"]).parent==base and Path(i["Path"]).resolve()==Path(i["Path"])]


def episodes(show=""):
    params = "&ParentId="+show if show else ""
    return b.items("/Items?Recursive=true&IncludeItemTypes=Episode&Fields=Path,ProviderIds,LockedFields"
                   "&Limit=10000"+params)


def technical(p, profile=None):
    try:
        data = json.loads(subprocess.check_output(
            ["/usr/lib/jellyfin-ffmpeg/ffprobe","-v","error","-protocol_whitelist","file",
             "-show_entries","format=duration:stream=codec_type,width,height,codec_name,channels,color_transfer:stream_tags=language:stream_disposition=attached_pic",
             "-of","json",str(p)],timeout=15,stderr=subprocess.DEVNULL))
        streams = data["streams"]
        videos=[s for s in streams if s["codec_type"]=="video" and not s.get("disposition",{}).get("attached_pic")]
        video = next(iter(videos))
        duration = float(data["format"].get("duration",0))
        def tracks(kind):
            return ", ".join(s.get("tags",{}).get("language","?") for s in streams
                             if s["codec_type"]==kind) or "—"
        if profile is not None and len(videos)==1 and 0<duration<86400:
            profile.update(width=video["width"],height=video["height"],duration=duration,
                           transfer=video.get("color_transfer","?"),
                           audio=[(s.get("tags",{}).get("language","?"),s.get("channels",0),s.get("codec_name","?"))
                                  for s in streams if s["codec_type"]=="audio"],
                           subs=[s.get("tags",{}).get("language","?") for s in streams if s["codec_type"]=="subtitle"])
        return (f"{video['width']} × {video['height']} · {video['codec_name']} · "+
                (f"{round(duration/60)} min" if duration else "Durée inconnue")+
                " · Audio "+tracks("audio")+" · Sous-titres "+tracks("subtitle"))
    except (OSError,ValueError,KeyError,StopIteration,subprocess.SubprocessError):
        return "Pistes non vérifiables"


def attach(row, p, dest, siblings):
    require(p.resolve()==p and dest.resolve()==dest, "Lien symbolique")
    require(len(os.fsencode(dest.name))<=250 and len(os.fsencode(dest.parent.name))<=250, "Nom trop long")
    require(p.stat().st_size>0, "Fichier vide")
    if dest.exists():
        require(dest.is_dir(), "Destination occupée")
        row["existing"] = dest.stat().st_ino
    files = []
    for f in siblings:
        if f == p or not f.name.casefold().startswith(p.stem.casefold()):
            continue
        suffix = f.name[len(p.stem):]
        if suffix.startswith((".", "-")):
            require(EXTRAS.fullmatch(suffix), "Association ambiguë : "+f.name)
            files.append([f.name,b.stamp(f)])
    files.append([p.name,b.stamp(p)])
    existing = {x.name.casefold() for x in dest.iterdir()} if dest.exists() else set()
    require((row.get("workflow") in ("normalize","tree") and dest==p.parent) or not any(name.casefold() in existing for name,_ in files), "Destination occupée")
    row.update(files=files,target=str(dest))


def prepare_names(r):
    p = Path(r["source"])
    folder = Path(r["target"])
    if r.get("episode"):
        series = re.sub(r" \[tmdbid-\d+\]$", "", folder.parent.name, flags=re.I)
        stem = safe_title(f"{series} - S{r['season']:02d}E{r['number']:02d}")
    else:
        stem = safe_title(re.sub(r" \[tmdbid-\d+\]$", "", folder.name, flags=re.I))
    require(not re.fullmatch(r"(?i)con|prn|aux|nul|com\d|lpt\d",stem), "Nom réservé")
    names = {name:stem+name[len(p.stem):] for name,_ in r["files"]}
    require(p.name in names and len(names)==len(r["files"]), "Liste des annexes invalide")
    existing = {x.name.casefold() for x in folder.iterdir()} if folder.exists() else set()
    targets = set()
    for new in names.values():
        require(len(os.fsencode(new))<=250, "Nom de fichier trop long")
        require(new.casefold() not in existing|targets, "Nom déjà utilisé : "+new)
        targets.add(new.casefold())
    require((stem+".nfo").casefold() not in existing, "Fiche locale déjà présente")
    r["filename"]=names[p.name]
    r["renames"]={a:z for a,z in names.items() if a!=z}


def finalize(rows):
    seen = Counter()
    for r in rows:
        if not r["reason"]:
            try:
                prepare_names(r)
            except (OSError,RuntimeError) as exc:
                r["reason"]=str(exc)
        for name,_ in r["files"]:
            seen[str(Path(r["source"]).parent/name).casefold()]+=1
            seen[str(Path(r["target"])/r.get("renames",{}).get(name,name)).casefold()]+=1
    for r in rows:
        if any(seen[str(Path(r["source"]).parent/name).casefold()]>1 or
               seen[str(Path(r["target"])/r.get("renames",{}).get(name,name)).casefold()]>1
               for name,_ in r["files"]):
            r["reason"]="Chemin partagé par plusieurs vidéos"
        r["id"]=b.identity(r)
    return rows


def film_plan(mode, compare=False):
    index = b.catalog()
    saved = mappings()
    rows = []
    initial = b.build(index)
    variants = {r["source"] for r in initial if r["reason"]=="Plusieurs versions possibles"}
    for old in initial:
        p = Path(old["source"])
        if old["library"]=="Animé" and EP.search(p.stem):
            continue
        item, protection = index.get(str(p), ({}, "Film non indexé"))
        row = dict(old,workflow=mode,files=[],reason="",notice=protection,label=p.name)
        rows.append(row)
        try:
            require(p.resolve()==p, "Lien interdit")
            key = row["key"] = choice_key(p)
            override = saved.get(key)
            require(item and protection!="Comptes non vérifiables", protection or "Non indexé")
            require(not (item.get("_playlist") or item.get("LockData") or item.get("LockedFields")
                    or item.get("_multiple") or len(item.get("MediaSources",[]))!=1),
                    "Liste de lecture, verrou ou source multiple")
            providers = override["providers"] if override else item.get("ProviderIds",{})
            year = override["year"] if override else item.get("ProductionYear")
            title = safe_title(override["name"] if override else item.get("Name",""))
            require(year and str(providers.get("Tmdb","")).isdecimal(), "Identifier avec TMDb")
            if not override:
                require(not re.match(r"^.+?\s+-\s+(?:19|20)\d{2}\s+-\s+\S",p.stem),
                        "Confirmer le film de la saga avec TMDb")
                _, parsed = org.detect_title_year_from_filename(p.stem)
                require(not parsed or parsed==year, "Année différente, confirmer avec TMDb")
            title = re.sub(r"\s*\("+str(year)+r"\)$","",title)
            dest = p.parent/f"{title} ({year}) [tmdbid-{providers['Tmdb']}]"
            # Confirming the same film keeps its metadata and collection links.
            original = item.get("ProviderIds") or {}
            confirmed = bool(override and original.get("Tmdb")==providers["Tmdb"]
                             and item.get("ProductionYear")==year
                             and all(not original.get(k) or original[k]==v
                                     for k,v in providers.items() if v and k in ("Imdb","Tvdb")))
            if confirmed:
                providers = original
            row.update(providers=providers,label=f"{title} ({year})",manual=bool(override and not confirmed),episode=False,
                       linked=item.get("_collection",False))
            if item.get("_collection"):
                require(not override or confirmed,
                        "Corriger d’abord l’appartenance au coffret dans Jellyfin")
            require(not dest.exists(), "Dossier déjà présent")
            attach(row,p,dest,sorted(p.parent.iterdir()))
        except (RuntimeError,OSError) as exc:
            row["reason"]=str(exc)
    # Manual matches and differently named releases can resolve to the same film.
    by_id = defaultdict(list)
    for r in rows:
        tmdb=(r.get("providers") or {}).get("Tmdb")
        if tmdb:
            by_id[r["library"],str(tmdb)].append(r["source"])
    for sources in by_id.values():
        if len(sources)>1:
            variants.update(sources)
    rows=[r for r in rows if (r["source"] in variants)==(mode=="versions")]
    if mode=="versions":
        for r in rows:
            p=Path(r["source"])
            if p.resolve()==p and p.is_file():
                r["technical"]=technical(p,r.setdefault("profile",{})) if compare else technical(p)
    grouped = defaultdict(list)
    for r in rows:
        if not r["reason"]:
            grouped[r["target"].casefold()].append(r)
    for group in grouped.values():
        if len(group)>1:
            for row in group:
                row["reason"]="Plusieurs fichiers pour ce titre, confirmer séparément les versions"
                if mode=="versions":
                    row["reason"]=""
                    p=Path(row["source"])
                    size=row["files"][-1][1][2]
                    resolution=row["technical"].split(" · ")[0]
                    suffix=f"{resolution} {p.suffix[1:].upper()} {size/1073741824:.2f} Gio"
                    row["target"]=row["target"].replace(" [tmdbid-",f" - {suffix} [tmdbid-")
                    if Path(row["target"]).exists() or len(os.fsencode(Path(row["target"]).name))>250:
                        row["reason"]="Destination indisponible"
    duplicates=Counter(row["target"].casefold() for row in rows if not row["reason"])
    for row in rows:
        if not row["reason"] and duplicates[row["target"].casefold()]>1:
            row["reason"]="Versions de même format, dossier ambigu"
    return finalize(rows)


def quality_plan():
    groups_by_film=defaultdict(list)
    for r in film_plan("versions",compare=True):
        tmdb=(r.get("providers") or {}).get("Tmdb")
        groups_by_film[r["library"],tmdb or r["source"]].append(r)
    result=[]
    for rows in groups_by_film.values():
        proposal=dict(label=rows[0]["label"],versions=rows,reason="")
        result.append(proposal)
        try:
            require(len(rows)==2,"Comparer manuellement ce groupe de versions")
            for r in rows:
                require(not r["reason"],r["reason"])
                require(not r.get("manual") and r["providers"].get("Tmdb"),"Identité à confirmer")
                require(r.get("profile") and r["profile"]["audio"],"Durée ou pistes non vérifiables")
            rows.sort(key=lambda r:r["profile"]["width"]*r["profile"]["height"],reverse=True)
            keep,other=rows
            a,c=keep["profile"],other["profile"]
            require(keep["label"]==other["label"] and keep["item"]!=other["item"],"Fiches différentes ou liées")
            for key in ("Imdb","Tvdb"):
                refs={r["providers"].get(key) for r in rows if r["providers"].get(key)}
                require(len(refs)<=1,"Références incompatibles")
            require(abs(a["duration"]-c["duration"])<=30,"Durées différentes de plus de 30 secondes")
            require(a["width"]>=c["width"] and a["height"]>=c["height"] and
                    a["width"]*a["height"]>=1.5*c["width"]*c["height"],"Résolutions trop proches")
            require(not other.get("notice") or other["notice"]=="Coffret ou liste de lecture",
                    "Historique ou données à préserver")
            require(not any(Path(name).suffix.lower() in (".srt",".ass",".vtt",".ssa",".sub",".idx",".nfo")
                            for name,_ in other["files"]),"Sous-titres ou fiche externe à préserver")
            langs=lambda p: {t[0] for t in p["audio"]}
            require(not (langs(c)-langs(a)-{"?","und"}),"Langue audio absente de la version proposée")
            warnings=[]
            if a["audio"]!=c["audio"] or langs(c)&{"?","und"}:
                warnings.append("Pistes audio différentes ou non identifiées")
            if Counter(c["subs"])-Counter(a["subs"]) or set(c["subs"])&{"?","und"}:
                warnings.append("Sous-titres supplémentaires ou non identifiés dans la version écartée")
            if a["transfer"]!=c["transfer"]:
                warnings.append("Rendu vidéo différent, vérifiez la compatibilité HDR")
            proposal.update(id=b.identity([keep["id"],other["id"]]),warnings=warnings)
        except RuntimeError as err:
            proposal["reason"]=str(err)
    return result


def quality_choice(ids):
    pair=next((x for x in quality_plan() if x.get("id") and [x["id"]]==ids),None)
    require(pair,"Comparaison modifiée ou indisponible. Actualisez les versions.")
    keep,other=pair["versions"]
    preserved,removed=snapshot([keep,other])
    require(set(removed["groups"])<=set(preserved["groups"]),"Le coffret ne contient pas la version conservée")
    require(all(not useful(v) or v==preserved["users"].get(uid) for uid,v in removed["users"].items()),
            "Historique distinct à préserver")
    for row in (keep,other):
        for name,signature in row["files"]:
            require(b.stamp(Path(row["source"]).parent/name)==signature,"Fichiers modifiés")
    return dict(other,keep=keep["source"],keepStamp=b.stamp(Path(keep["source"])),
                label=other["label"]+" · "+Path(other["source"]).name,backup=removed)


def season_plan(scope):
    anime = scope=="anime"
    saved = mappings().get("anime") if anime else None
    if anime:
        root = b.ROOT/"Animé"
        found = [i for i in shows() if saved and i["providers"].get("Tmdb")==saved["providers"]["Tmdb"]]
        require(len(found)<=1, "Plusieurs séries correspondent")
        series = found[0] if found else None
        series_path = Path(series["path"]) if series else None
        if saved and not series:
            series_path = b.ROOT/"Serie"/(safe_title(saved["name"])+f" ({saved['year']}) [tmdbid-{saved['providers']['Tmdb']}]")
            require(not series_path.exists(), "Dossier de série non indexé")
        title = saved["name"] if saved else "Animé à identifier"
        index = {x["Path"]:x for x in b.items("/Items"+b.QUERY+"&Fields=Path,ProviderIds")
                 if x.get("Path") and Path(x["Path"]).parent==root}
        paths = sorted(p for p in root.iterdir() if p.suffix.lower() in org.VIDEO_EXTENSIONS and EP.search(p.stem))
    else:
        series = next((s for s in shows() if s["id"]==scope),None)
        require(series, "Série introuvable")
        title = series["name"]
        root = series_path = Path(series["path"])
        index = {}
        for i in episodes(scope):
            if not i.get("Path"):
                continue
            if i["Path"] in index:
                index[i["Path"]]["multiple"]=True
            else:
                index[i["Path"]]=i
        paths = sorted(Path(p) for p in index if Path(p).is_relative_to(root))
    require(root.resolve()==root, "Racine invalide")
    rows = []
    siblings = {}
    existing = defaultdict(list)
    if series_path and series_path.is_dir():
        require(series_path.resolve()==series_path, "Lien de série")
        for d in series_path.iterdir():
            match = re.fullmatch(r"(?i)(?:saison|season)[ ._-]*(\d+)",d.name)
            if match and d.is_dir():
                existing[int(match[1])].append(d)
    for p in paths:
        item = index.get(str(p), {})
        match = numbering(p.stem)
        season,number = (match if anime and match else
                         (item.get("ParentIndexNumber"),item.get("IndexNumber")))
        row = dict(source=str(p),target=str(p.parent),library="Animé" if anime else "Serie",
                   episode=True,workflow="anime" if anime else "episodes",scope=scope,
                   item=item.get("Id"),art=series["id"] if series else None,season=season,number=number,
                   providers={} if anime else item.get("ProviderIds",{}),reason="",files=[],label=p.name)
        rows.append(row)
        try:
            require(isinstance(season,int) and season>=0 and isinstance(number,int) and number>0,
                    "Saison ou numéro manquant")
            row["label"]=f"{title} · S{season:02d}E{number:02d}"+(" · "+item["Name"] if not anime else "")
            require(not anime or saved, "Choisir la série dans le plugin")
            require(item.get("Id"), "Vidéo non indexée")
            require(not item.get("multiple") and not item.get("IndexNumberEnd")
                    and not item.get("LockData") and not item.get("LockedFields"), "Épisode multiple ou verrouillé")
            require(match==(season,number) and len(EP.findall(p.stem))==1
                    and not MULTI_EP.search(p.stem), "Numérotation à confirmer")
            require(anime or any(row["providers"].get(k) for k in ("Tmdb","Tvdb","Imdb")),
                    "Épisode sans référence externe")
            require(len(existing[season])<=1, "Deux dossiers pour cette saison")
            dest = existing[season][0] if existing[season] else series_path/f"Saison {season:02d}"
            row["target"]=str(dest)
            row["seriesProviders"]=saved["providers"] if anime else series["providers"]
            require(p.parent!=dest,"Déjà rangé")
            require(p.suffix.lower() in org.VIDEO_EXTENSIONS and p.resolve()==p, "Format ou lien non pris en charge")
            if p.parent not in siblings:
                siblings[p.parent]=sorted(p.parent.iterdir())
            attach(row,p,dest,siblings[p.parent])
        except (RuntimeError,OSError) as exc:
            row["reason"]=str(exc)
    counts=Counter((r["season"],r["number"]) for r in rows)
    for r in rows:
        if counts[r["season"],r["number"]]>1 and r["number"]:
            r["reason"]="Plusieurs versions de cet épisode"
    if anime and saved:
        folders=b.api("/Library/VirtualFolders")
        enabled=any(str(root) in v.get("Locations",[]) and v.get("LibraryOptions",{}).get("Enabled",True)
                    for v in folders)
        if not enabled:
            for r in rows:
                if not r["reason"]:
                    r["reason"]="Bibliothèque Animés désactivée, historiques non vérifiables"
    return finalize(rows)


def userdata(item, uid):
    return b.api("/UserItems/"+item+"/UserData?userId="+uid)


def state(data):
    return {k:data[k] for k in FIELDS if data.get(k) is not None}


def useful(data):
    return any(data.get(k) for k in FIELDS) or any(k in data for k in ("Likes","Rating"))


def groups(item,uid):
    return {g["Id"]:g["Name"] for g in b.items("/Items/"+item+"/Collections?userId="+uid+"&limit=10000")}


def accounts():
    users=b.api("/Users")
    require(users,"Aucun profil")
    return [u["Id"] for u in sorted(users,key=lambda u:not u["Policy"].get("IsAdministrator"))]


def local_nfo(info, row):
    from xml.etree import ElementTree as xml
    root = xml.Element("episodedetails" if row.get("episode") else "movie")
    def add(parent, tag, value, **attrs):
        if value is not None and value != "":
            xml.SubElement(parent,tag,attrs).text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]","",str(value))
    for key,tag in (("Name","title"),("OriginalTitle","originaltitle"),("Overview","plot"),
                    ("ProductionYear","year"),("CommunityRating","rating"),
                    ("CriticRating","criticrating"),("OfficialRating","mpaa")):
        add(root,tag,info.get(key))
    if row.get("episode"):
        add(root,"season",row["season"])
        add(root,"episode",row["number"])
        add(root,"episodenumberend",row.get("number_end"))
    add(root,"premiered",(info.get("PremiereDate") or "")[:10])
    for key,tag in (("Genres","genre"),("Tags","tag"),("Taglines","tagline"),
                    ("ProductionLocations","country"),("Studios","studio")):
        for value in info.get(key) or []:
            add(root,tag,value.get("Name") if isinstance(value,dict) else value)
    for key in ("Tmdb","Imdb","Tvdb"):
        value=(info.get("ProviderIds") or {}).get(key)
        add(root,"uniqueid",value,type=key.lower())
        add(root,key.lower()+"id",value)
    for person in info.get("People") or []:
        if person.get("Type")=="Actor":
            actor=xml.SubElement(root,"actor")
            add(actor,"name",person.get("Name"))
            add(actor,"role",person.get("Role"))
        elif person.get("Type") in ("Director","Writer"):
            add(root,"director" if person["Type"]=="Director" else "credits",person.get("Name"))
    return xml.tostring(root, encoding="utf-8", xml_declaration=True).decode()


def capture(rows):
    admin=accounts()[0]
    result=[]
    for n,r in enumerate(rows,1):
        b.progress("metadata",n-1,len(rows),Path(r["source"]).name)
        dto=b.api("/Items/"+r["item"]+"?userId="+admin+
                  "&fields=Path,ProviderIds,Overview,People,Studios,Tags")
        require(dto.get("Path")==r["source"] and dto.get("Id")==r["item"],"Fiche déplacée")
        info={key:dto[key] for key in ("Name","OriginalTitle","Overview","ProductionYear","Genres",
              "ProviderIds","People","Studios","Tags","Taglines","ProductionLocations","OfficialRating",
              "CommunityRating","CriticRating","PremiereDate","ParentIndexNumber","IndexNumber","IndexNumberEnd") if key in dto}
        result.append(info)
        existing=any(name.lower().endswith(".nfo") for name,_ in r["files"])
        if r.get("manual") or r.get("workflow")=="anime":
            require(not existing,"Vérifiez la fiche NFO avant de changer d’identité")
            continue
        ids={k:v for k,v in r["providers"].items() if k in ("Tmdb","Imdb","Tvdb") and v}
        require(info.get("Name") and (r.get("compact") or (ids and all(
                (info.get("ProviderIds") or {}).get(k)==v for k,v in ids.items()))),
                "Identité modifiée depuis la simulation")
        if r.get("episode"):
            found=(info.get("ParentIndexNumber"),info.get("IndexNumber"))
            expected=(r["season"],r["number"])
            require(found==expected or (r.get("compact") and
                    found[0] in (None,expected[0]) and found[1] in (None,expected[1])),
                    "Numéro d’épisode modifié")
            require(not r.get("number_end") or info.get("IndexNumberEnd")==r["number_end"],
                    "Numéro d’épisode modifié")
        if not existing:
            info["nfo"]=local_nfo(info,r)
    return result


def snapshot(rows, reverse=False):
    users=accounts()
    result=[]
    playlists=set()
    for uid in users:
        prefix="/Users/"+uid+"/Items?"
        for group in b.items(prefix+"Recursive=true&IncludeItemTypes=Playlist&Limit=10000"):
            playlists.update(i["Id"] for i in b.items(prefix+"ParentId="+group["Id"]+"&Limit=10000"))
    for n,r in enumerate(rows,1):
        key=r["current"] if reverse else r["item"]
        require(key not in playlists, "Liste de lecture à conserver : "+r["label"])
        users_data={}
        for uid in users:
            try:
                data=userdata(key,uid)
            except urllib.error.HTTPError as error:
                raise RuntimeError(f"Historique inaccessible pour un profil ({error.code}) · "+r["label"]) from error
            require("Played" in data and "IsFavorite" in data, "Historique incomplet")
            users_data[uid]=state(data)
        memberships=groups(key,users[0]) if not r.get("episode") else {}
        if r.get("linked") and not reverse:
            require(memberships,"Coffret non vérifiable")
        if r.get("manual") and not reverse:
            require(not memberships,"Vérifiez le coffret avant de remplacer la fiche.")
        result.append(dict(users=users_data,groups=memberships))
        b.progress("snapshot",n,len(rows),r["label"])
    return result


def restore_user(key,uid,old):
    if not useful(old):
        return
    now=state(userdata(key,uid))
    if all(now.get(k)==v for k,v in old.items()):
        return
    require(not useful(now) or all(v==old.get(k) or (not v and k not in ("Rating","Likes"))
                                  for k,v in now.items()),
            "Historique plus récent ou différent, aucune donnée écrasée")
    post("/UserItems/"+key+"/UserData?userId="+uid, old)
    after=state(userdata(key,uid))
    require(all(after.get(k)==v for k,v in old.items()),"Historique à vérifier après restauration")


def restore_groups(key,old,uid):
    if not old:
        return
    current=groups(key,uid)
    for gid,name in old.items():
        if gid in current:
            continue
        boxes=b.items("/Items?Recursive=true&IncludeItemTypes=BoxSet&Limit=10000")
        matches=[g for g in boxes if g["Id"]==gid] or [g for g in boxes if g["Name"]==name]
        require(len(matches)<=1,"Coffret ambigu : "+name)
        if matches:
            target=matches[0]["Id"]
            post("/Collections/"+target+"/Items?ids="+key)
        else:
            created=post("/Collections?"+urllib.parse.urlencode({"name":name,"ids":key}))
            target=created["Id"]
        require(target in groups(key,uid),"Coffret à vérifier : "+name)


def plan(mode, args):
    if mode in ("advanced","versions"):
        return film_plan(mode)
    if mode=="anime":
        return season_plan("anime")
    require(mode=="episodes" and len(args)==1,"Série manquante")
    return season_plan(args[0])


def lookup_index(job, reverse=False):
    episode = job["rows"][0].get("episode")
    old_anime = job["rows"][0].get("workflow")=="anime" and reverse
    records = episodes() if episode and not old_anime else b.items("/Items"+b.QUERY+"&Fields=Path,ProviderIds")
    by_path = defaultdict(list)
    for i in records:
        if i.get("Path"):
            by_path[i["Path"]].append(i)
    return by_path


def resolve(job, reverse=False, index=None):
    if index is None:
        index = lookup_index(job, reverse)
    waiting, conflict, incomplete = [], [], []
    for r in job["rows"]:
        a = r["source"]
        z = str(b.destination(r))
        if reverse:
            a,z = z,a
        if len(index[z])!=1 or (a!=z and index[a]):
            waiting.append(r["label"])
            continue
        i = index[z][0]
        r["current"] = i["Id"]
        if r.get("episode") and not (reverse and r["workflow"]=="anime"):
            if reverse and r.get("compact") and i["Id"]==r["item"]:
                continue
            season, number = i.get("ParentIndexNumber"), i.get("IndexNumber")
            if ((season is not None and season != r["season"]) or
                    (number is not None and number != r["number"])):
                conflict.append(r["label"])
                continue
            end = i.get("IndexNumberEnd")
            if r.get("number_end") and end is None:
                incomplete.append(r["label"])
                continue
            if r.get("number_end") and end != r["number_end"]:
                conflict.append(r["label"])
                continue
            if r["workflow"]=="episodes" and i.get("SeriesId") and i["SeriesId"]!=r["scope"]:
                conflict.append(r["label"])
                continue
            if season is None or number is None or not i.get("SeriesId"):
                incomplete.append(r["label"])
                continue
            if r["workflow"]=="anime":
                series=next((x for x in shows() if x["id"]==i.get("SeriesId")),None)
                require(series and series["providers"].get("Tmdb")==r["seriesProviders"]["Tmdb"],
                        "Série à vérifier : "+r["label"])
                continue
        expected = r.get("before",{}) if reverse else r["providers"]
        ids = {k:v for k,v in expected.items() if k in ("Tmdb","Imdb","Tvdb") and v}
        if not r.get("episode") and ("Tmdb" in ids or "Imdb" in ids):
            ids.pop("Tvdb",None)
        current = i.get("ProviderIds",{})
        if any(current.get(k) and current[k]!=v for k,v in ids.items()):
            conflict.append(r["label"])
        elif r.get("episode"):
            # Series, season and episode number were checked above. Some Jellyfin
            # providers never return an episode ID, so missing IDs alone are not
            # evidence that this uniquely indexed episode changed.
            continue
        elif r.get("compact") and not reverse and not ids and any(current.get(k) for k in ("Tmdb","Tvdb","Imdb")):
            # Number and series identity are checked separately in resolve and finish.
            continue
        elif not ids or any(not current.get(k) for k in ids):
            if reverse and i["Id"]==r["item"] and not ids:
                continue
            waiting.append(r["label"])
    require(not waiting and not conflict and not incomplete, " · ".join(filter(None,[
        f"Identité différente : {len(conflict)} ({conflict[0]})" if conflict else "",
        f"En attente · Indexation incomplète pour {len(incomplete)}/{len(job['rows'])} épisodes. "
        "Attendez la fin de l’analyse ou indexez la médiathèque si elle est inactive." if incomplete else "",
        "En attente : "+", ".join(waiting) if waiting else ""])))


def recoverable(job, r, info, index):
    if job["state"]!="pending" or r.get("episode") or r.get("manual") or not info.get("nfo"):
        return False
    target=b.destination(r)
    if str(target.with_suffix(".nfo")) not in job.get("generated",{}) or index.get(r["source"]):
        return False
    matches=index.get(str(target),[])
    if len(matches)!=1:
        return False
    ids=matches[0].get("ProviderIds") or {}
    saved=info.get("ProviderIds") or {}
    return (bool(ids.get("Tmdb")) and ids["Tmdb"]==saved.get("Tmdb")==r["providers"].get("Tmdb")
            and bool(saved.get("Imdb")) and saved["Imdb"]==r["providers"].get("Imdb")
            and not ids.get("Imdb") and bool(info.get("ProductionYear")))


def recover_missing(job):
    if job["state"]!="pending" or not job.get("metadata") or job["rows"][0].get("episode"):
        return
    if not any((m.get("ProviderIds") or {}).get("Imdb") for m in job["metadata"]):
        return
    index=lookup_index(job)
    todo=[(r,m) for r,m in zip(job["rows"],job["metadata"],strict=True)
          if recoverable(job,r,m,index)]
    if not todo:
        return
    b.idle()
    admin=accounts()[0]
    for n,(r,m) in enumerate(todo,1):
        target=b.destination(r)
        path=target.with_suffix(".nfo")
        require(b.stamp(path)==job["generated"][str(path)] and path.read_bytes()==m["nfo"].encode("utf-8"),
                "Fiche locale modifiée : "+str(path))
        key=index[str(target)][0]["Id"]
        url="/Items/"+key+"?userId="+admin
        dto=b.api(url)
        ids=dto.get("ProviderIds") or {}
        if (dto.get("Type")!="Movie" or dto.get("Path")!=str(target)
                or dto.get("LockData") or dto.get("LockedFields") or dto.get("Overview")
                or dto.get("Name") not in (target.parent.name,m["Name"])
                or dto.get("ProductionYear") not in (None,m["ProductionYear"])
                or not dto.get("Etag") or ids.get("Imdb") or ids.get("Tmdb")!=m["ProviderIds"]["Tmdb"]
                or any(ids.get(k) and ids[k]!=v for k,v in m["ProviderIds"].items() if v)):
            continue
        job.setdefault("beforeRecovery",{}).setdefault(key,dict(dto))
        b.save(job)
        for field in ("Name","Overview","OriginalTitle","OfficialRating","CommunityRating",
                      "CriticRating","ProductionYear","Genres","ProductionLocations","Tags",
                      "Taglines","Studios","People","PremiereDate"):
            if m.get(field) and (not dto.get(field) or field=="Name"):
                dto[field]=m[field]
        dto["ProviderIds"]={**m["ProviderIds"],**ids}
        dto.pop("UserData",None)
        dto.pop("Trickplay",None)
        dto.pop("SortName",None)
        if b.api(url).get("Etag")!=dto["Etag"]:
            continue
        post("/Items/"+key,dto)
        b.progress("metadata",n,len(todo),m["Name"])


def finish(job, action, index=None, parents=None, on_sync=None):
    reverse = job["state"]=="returning"
    require(job["state"] in ("pending","verified","returning","moving","restoring"),"Lot fermé")
    if action=="undo" and job["state"] in ("moving","restoring"):
        b.idle()
        b.restore(job)
        job["state"]="returning"
        b.save(job)
        return {"message":"Retour à contrôler. "+b.refresh(job)}
    if action=="verify":
        b.check_files(job,reverse)
    else:
        for a,z,s in b.steps(job):
            if reverse:
                a,z=z,a
            require(b.stamp(z)==s and (a==z or not os.path.lexists(a)),"Chemin en conflit : "+str(z))
    if action=="undo" and not reverse and job["state"]=="pending":
        # A wrong provider match must not prevent return to the original path.
        index=lookup_index(job)
        for r in job["rows"]:
            key=str(b.destination(r))
            require(len(index[key])==1,"Attendre l’indexation avant le retour")
            r["current"]=index[key][0]["Id"]
    else:
        if action=="verify":
            recover_missing(job)
        resolve(job,reverse,index)
    if job.get("tree"):
        import series_tree
        parent = series_tree.parent_id(job,reverse) if parents is None else series_tree.parent_id(job,reverse,parents)
        parents = index if index is not None else lookup_index(job,reverse)
        for row in job["rows"]:
            path = row["source"] if reverse else str(b.destination(row))
            require(len(parents[path])==1 and parents[path][0].get("SeriesId")==parent,"Série différente")
    if action=="undo":
        require(not reverse,"Retour déjà effectué")
        latest=snapshot(job["rows"],True)
        if job.get("tree"):
            latest_parent, = snapshot([dict(item=parent,label=job["series"]["name"])])
            if job["state"]=="verified":
                job["seriesSnapshot"]=latest_parent
            else:
                require(all(not useful(v) or job["seriesSnapshot"]["users"].get(uid)==v
                            for uid,v in latest_parent["users"].items()),"Historique de série modifié")
        if job["state"]=="verified":
            job["originalSnapshots"]=job["snapshots"]
            job["snapshots"]=latest
        else:
            for new,old in zip(latest,job["snapshots"]):
                require(all(not useful(v) or v==old["users"].get(uid) for uid,v in new["users"].items()),
                        "De nouvelles données de lecture nécessitent une vérification")
        b.idle()
        b.save(job)
        b.restore(job)
        job["state"]="returning"
        b.save(job)
        return {"message":"Chemins restaurés. Vérifiez le retour après réindexation. "+b.refresh(job)}
    if job["state"]=="verified":
        return {"message":"Fichiers et identités vérifiés. Les lectures récentes sont conservées."}
    users=accounts()
    b.idle()
    for n,(r,snap) in enumerate(zip(job["rows"],job["snapshots"]),1):
        require(set(users)==set(snap["users"]),"Liste des comptes modifiée")
        for uid,data in snap["users"].items():
            restore_user(r["current"],uid,data)
        restore_groups(r["current"],snap["groups"],users[0])
        if on_sync:
            on_sync(n)
        else:
            b.progress("sync",n,len(job["rows"]),r["label"])
    if job.get("tree"):
        saved = job["seriesSnapshot"]
        require(set(users)==set(saved["users"]),"Comptes modifiés")
        for uid,data in saved["users"].items():
            restore_user(parent,uid,data)
        restore_groups(parent,saved["groups"],users[0])
    job["state"]="restored" if reverse else "verified"
    b.save(job)
    return {"message":"Chemins, identités, historiques et coffrets vérifiés."+b.warning_summary(job)}


def handle(action, ids, jobs):
    if action=="lookup":
        require(len(ids)==2,"Recherche incomplète")
        return {"hits":lookup(*ids)}
    if action=="assign":
        require(len(ids) in (2,3),"Identification incomplète")
        if len(ids)==2:
            return assign(*ids)
        key,tmdb,mode=ids
        require(mode in ("advanced","versions","anime") and (key=="anime")== (mode=="anime"),
                "Mode d’identification invalide")
        saved=assign(key,tmdb)
        try:
            # Recheck shared paths and version groups before returning new selection IDs.
            saved["rows"]=plan(mode,[])
        except (OSError,ValueError,RuntimeError):
            saved["message"]+=" Les destinations n’ont pas pu être vérifiées."
        return saved
    if action=="shows":
        return {"shows":shows()}
    if action in ("advanced","episodes","versions","anime"):
        rows=plan(action,ids)
        return {"rows":rows,"limit":b.LIMIT,"mapping":mappings().get("anime") if action=="anime" else None}
    if action=="migrate":
        require(len(ids)>=3 and len(ids)<=b.LIMIT+2,"Lot incorrect")
        mode,scope,*selection=ids
        require(mode in ("advanced","episodes","versions","anime"),"Plan inconnu")
        require(not any(j["state"] in ("pending","moving","restoring","returning") for j in jobs),
                "Vérifiez ou annulez le lot précédent")
        chosen=[r for r in plan(mode,[scope]) if r["id"] in selection and not r["reason"]]
        require(len(chosen)==len(selection),"Sélection modifiée, actualisez le plan")
        b.idle()
        data=snapshot(chosen)
        metadata=capture(chosen)
        for row,info in zip(chosen,metadata):
            row["before"]=info.get("ProviderIds",{})
            row["episode"]=row.get("episode",False)
        b.idle()
        job=b.execute(chosen,data,metadata)
        return {"message":f"{len(chosen)} vidéos rangées. "+b.refresh(job)}
    raise ValueError("Action invalide")
