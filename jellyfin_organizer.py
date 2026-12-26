#!/usr/bin/env python3
"""
Jellyfin organizer (safe-first).

Python 3.8 compatible.
Default behavior is read-only.
"""

import argparse
import datetime as dt
import hashlib
import stat
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

VIDEO_EXTENSIONS = {
    ".mkv", ".mp4", ".avi", ".mov", ".m4v", ".wmv", ".ts", ".m2ts", ".webm"
}
ASSET_EXTENSIONS = {
    ".nfo", ".srt", ".ass", ".ssa", ".sub", ".idx", ".jpg", ".jpeg", ".png", ".webp"
}
ART_SUFFIX = re.compile(r"-(?:poster|backdrop|landscape|logo)[0-9]*$", re.I)


def utc_now_iso() -> str:
    return dt.datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def ensure_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def load_kv_file(path: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not os.path.exists(path):
        return out
    with open(path, "r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip()
    return out


def jellyfin_api_key(path: str = "/etc/jellyfin/organizer/api.env") -> str:
    return os.environ.get("JELLYFIN_API_KEY", "").strip() or load_kv_file(path).get("JELLYFIN_API_KEY", "")


def slugify_name(value: str) -> str:
    value = value.strip().replace("/", "-")
    value = re.sub(r"\s+", " ", value)
    return value


def detect_title_year_from_filename(filename_no_ext: str) -> Tuple[str, Optional[int]]:
    cleaned = filename_no_ext.replace(".", " ").replace("_", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    year_match = re.search(r"\b(19\d{2}|20\d{2}|21\d{2})\b", cleaned)
    year = int(year_match.group(1)) if year_match else None
    if year_match:
        title = cleaned[: year_match.start()].strip(" -_.([{")
    else:
        title = cleaned
    if not title:
        title = filename_no_ext
    return title, year


def list_dir_non_recursive(path: str) -> Tuple[List[os.DirEntry], List[str]]:
    entries: List[os.DirEntry] = []
    errors: List[str] = []
    try:
        with os.scandir(path) as iterator:
            for entry in iterator:
                entries.append(entry)
    except Exception as exc:  # noqa: BLE001
        errors.append("Cannot read {0}: {1}".format(path, exc))
    return entries, errors


class JellyfinApiClient:
    AUTH_X_EMBY_TOKEN = "x-emby-token"
    AUTH_X_MEDIABROWSER_TOKEN = "x-mediabrowser-token"
    AUTH_QUERY_API_KEY = "query-api-key"
    AUTH_AUTHORIZATION_HEADER = "authorization-header"

    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout: int = 20,
        auth_strategy: str = AUTH_X_EMBY_TOKEN,
        client_name: str = "jellyfin-organizer",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.auth_strategy = auth_strategy
        self.client_name = client_name
        self.device_name = "nas-script"
        self.device_id = "jellyfin-organizer-v1"

    def _build_auth_header(self) -> str:
        return (
            'MediaBrowser Client="{0}", Device="{1}", DeviceId="{2}", Version="1.0.0", Token="{3}"'
        ).format(self.client_name, self.device_name, self.device_id, self.api_key)

    def _build_request(
        self,
        path: str,
        query: Optional[Dict[str, str]] = None,
    ) -> urllib.request.Request:
        url = self.base_url + path
        final_query: Dict[str, str] = {}
        if query:
            final_query.update(query)

        if self.auth_strategy == self.AUTH_QUERY_API_KEY:
            final_query["api_key"] = self.api_key

        if final_query:
            url += "?" + urllib.parse.urlencode(final_query)

        req = urllib.request.Request(url)
        req.add_header("Accept", "application/json")

        if self.auth_strategy == self.AUTH_X_EMBY_TOKEN:
            req.add_header("X-Emby-Token", self.api_key)
        elif self.auth_strategy == self.AUTH_X_MEDIABROWSER_TOKEN:
            req.add_header("X-MediaBrowser-Token", self.api_key)
        elif self.auth_strategy == self.AUTH_AUTHORIZATION_HEADER:
            req.add_header("Authorization", self._build_auth_header())

        return req

    def _request_json(self, path: str, query: Optional[Dict[str, str]] = None) -> Dict:
        req = self._build_request(path=path, query=query)
        with urllib.request.urlopen(req, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def get_system_info_public(self) -> Dict:
        url = self.base_url + "/System/Info/Public"
        req = urllib.request.Request(url)
        req.add_header("Accept", "application/json")
        with urllib.request.urlopen(req, timeout=self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def get_media_folders(self) -> Dict:
        return self._request_json("/Library/MediaFolders")

    def get_items_page(self, start_index: int, limit: int) -> Dict:
        query = {
            "Recursive": "true",
            "IncludeItemTypes": "Movie,Series,Season,Episode",
            "Fields": "Path,ProviderIds,MediaSources,ProductionYear,OriginalTitle",
            "StartIndex": str(start_index),
            "Limit": str(limit),
        }
        return self._request_json("/Items", query=query)


def run_scan(args: argparse.Namespace) -> Dict:
    report: Dict = {
        "generated_at": utc_now_iso(),
        "mode": "scan",
        "root": args.media_root,
        "libraries": {},
        "warnings": [],
        "errors": [],
        "jellyfin": {
            "base_url": args.jellyfin_url,
            "api_enabled": False,
            "api_auth_strategy": None,
            "api_auth_attempts": [],
            "public_info": {},
            "media_folders": [],
            "items_summary": {},
            "sample_items": [],
        },
    }

    for library_name in args.libraries:
        path = os.path.join(args.media_root, library_name)
        library_info = {
            "path": path,
            "exists": os.path.isdir(path),
            "root_files": [],
            "root_dirs": [],
            "counts": {
                "root_file_count": 0,
                "root_dir_count": 0,
                "root_video_count": 0,
                "root_asset_count": 0,
                "root_other_count": 0,
            },
            "errors": [],
        }

        if library_info["exists"]:
            entries, read_errors = list_dir_non_recursive(path)
            library_info["errors"].extend(read_errors)
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    library_info["root_dirs"].append(entry.name)
                    library_info["counts"]["root_dir_count"] += 1
                    continue

                library_info["counts"]["root_file_count"] += 1
                ext = os.path.splitext(entry.name)[1].lower()
                if ext in VIDEO_EXTENSIONS:
                    kind = "video"
                    library_info["counts"]["root_video_count"] += 1
                elif ext in ASSET_EXTENSIONS:
                    kind = "asset"
                    library_info["counts"]["root_asset_count"] += 1
                else:
                    kind = "other"
                    library_info["counts"]["root_other_count"] += 1

                library_info["root_files"].append(
                    {
                        "name": entry.name,
                        "kind": kind,
                        "size": entry.stat(follow_symlinks=False).st_size,
                    }
                )
        else:
            library_info["errors"].append("Directory does not exist")

        report["libraries"][library_name] = library_info

    try:
        public_info_url = args.jellyfin_url.rstrip("/") + "/System/Info/Public"
        req = urllib.request.Request(public_info_url)
        req.add_header("Accept", "application/json")
        with urllib.request.urlopen(req, timeout=15) as response:
            report["jellyfin"]["public_info"] = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        report["warnings"].append("Jellyfin public endpoint unavailable: {0}".format(exc))

    if args.api_key:
        clients = [
            JellyfinApiClient(args.jellyfin_url, args.api_key, auth_strategy=JellyfinApiClient.AUTH_AUTHORIZATION_HEADER),
            JellyfinApiClient(args.jellyfin_url, args.api_key, auth_strategy=JellyfinApiClient.AUTH_X_EMBY_TOKEN),
            JellyfinApiClient(args.jellyfin_url, args.api_key, auth_strategy=JellyfinApiClient.AUTH_X_MEDIABROWSER_TOKEN),
            JellyfinApiClient(args.jellyfin_url, args.api_key, auth_strategy=JellyfinApiClient.AUTH_QUERY_API_KEY),
        ]
        report["jellyfin"]["api_enabled"] = True
        last_error: Optional[Exception] = None
        selected_client: Optional[JellyfinApiClient] = None
        folders_payload: Dict = {}

        for client in clients:
            attempt = {"strategy": client.auth_strategy, "ok": False, "error": ""}
            try:
                folders_payload = client.get_media_folders()
                attempt["ok"] = True
                report["jellyfin"]["api_auth_attempts"].append(attempt)
                selected_client = client
                report["jellyfin"]["api_auth_strategy"] = client.auth_strategy
                break
            except urllib.error.HTTPError as exc:
                attempt["error"] = "HTTP {0}".format(exc.code)
                last_error = exc
            except Exception as exc:  # noqa: BLE001
                attempt["error"] = str(exc)
                last_error = exc
            report["jellyfin"]["api_auth_attempts"].append(attempt)

        if selected_client is None:
            if isinstance(last_error, urllib.error.HTTPError):
                report["errors"].append("Jellyfin API HTTP error: {0}".format(last_error))
            elif last_error is not None:
                report["errors"].append("Jellyfin API error: {0}".format(last_error))
            else:
                report["errors"].append("Jellyfin API error: authentication failed with all strategies")
        else:
            report["jellyfin"]["media_folders"] = folders_payload.get("Items", [])

            limit = 500
            start_index = 0
            total = 0
            type_counts = defaultdict(int)
            sample_items: List[Dict] = []
            while True:
                page = client.get_items_page(start_index=start_index, limit=limit)
                items = page.get("Items", [])
                if not items:
                    break
                for item in items:
                    total += 1
                    item_type = item.get("Type", "Unknown")
                    type_counts[item_type] += 1
                    if len(sample_items) < 80:
                        sample_items.append(
                            {
                                "Id": item.get("Id"),
                                "Name": item.get("Name"),
                                "Type": item_type,
                                "ProductionYear": item.get("ProductionYear"),
                                "Path": item.get("Path"),
                                "ProviderIds": item.get("ProviderIds", {}),
                            }
                        )
                start_index += len(items)
                if len(items) < limit:
                    break

            report["jellyfin"]["items_summary"] = {
                "total_items": total,
                "type_counts": dict(type_counts),
                "page_size": limit,
            }
            report["jellyfin"]["sample_items"] = sample_items
    else:
        report["warnings"].append(
            "No API key loaded. API inventory skipped (filesystem inventory is complete)."
        )

    return report


def build_dry_run_plan(scan_report: Dict, args: argparse.Namespace) -> Dict:
    plan: Dict = {
        "generated_at": utc_now_iso(),
        "mode": "dry-run",
        "rules": {
            "read_only": True,
            "no_delete": True,
            "no_overwrite": True,
            "video_filename_preserved": True,
        },
        "moves": [],
        "collisions": [],
        "orphans": [],
        "warnings": [],
    }

    target_libraries = [name for name in args.libraries if name in ("Films", "Dessin Animé", "Animé")]
    for library_name in target_libraries:
        library = scan_report["libraries"].get(library_name, {})
        library_path = library.get("path")
        if not library_path or not os.path.isdir(library_path):
            continue

        by_base = defaultdict(list)
        video_bases = {
            os.path.splitext(item["name"])[0]
            for item in library.get("root_files", []) if item["kind"] == "video"
        }
        for file_item in library.get("root_files", []):
            name = file_item["name"]
            ext = os.path.splitext(name)[1].lower()
            base = os.path.splitext(name)[0]
            if ext in {".jpg", ".jpeg", ".png", ".webp"} and base not in video_bases:
                base = ART_SUFFIX.sub("", base)
            by_base[base].append(file_item)

        existing_dirs = set(library.get("root_dirs", []))
        for name in sorted(existing_dirs):
            base, ext = os.path.splitext(name)
            if ext.lower() == ".trickplay":
                by_base[base].append({"name": name, "kind": "trickplay"})
        for base, items in by_base.items():
            has_video = any(os.path.splitext(item["name"])[1].lower() in VIDEO_EXTENSIONS for item in items)
            if not has_video:
                plan["orphans"].append(
                    {
                        "library": library_name,
                        "base": base,
                        "reason": "assets_without_video",
                        "files": [item["name"] for item in items],
                    }
                )
                continue

            title, year = detect_title_year_from_filename(base)
            target_folder_name = "{0} ({1})".format(slugify_name(title), year) if year else slugify_name(title)
            target_folder_path = os.path.join(library_path, target_folder_name)

            if base in existing_dirs and target_folder_name != base:
                plan["warnings"].append(
                    "Potential naming drift in {0}: existing dir '{1}' and computed target '{2}'".format(
                        library_name, base, target_folder_name
                    )
                )

            for item in items:
                source_path = os.path.join(library_path, item["name"])
                destination_path = os.path.join(target_folder_path, item["name"])
                reason = None
                if os.path.islink(source_path) or os.path.islink(target_folder_path):
                    reason = "symbolic_link"
                elif os.path.lexists(target_folder_path) and not os.path.isdir(target_folder_path):
                    reason = "target_not_directory"
                elif os.path.lexists(destination_path):
                    reason = "destination_exists"
                if reason:
                    plan["collisions"].append(
                        {
                            "library": library_name,
                            "source": source_path,
                            "destination": destination_path,
                            "reason": reason,
                        }
                    )
                    continue

                plan["moves"].append(
                    {
                        "library": library_name,
                        "source": source_path,
                        "destination": destination_path,
                        "target_folder": target_folder_path,
                        "kind": item["kind"],
                    }
                )

    return plan


def write_json(path: str, payload: Dict) -> None:
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)


def write_markdown_scan(path: str, report: Dict) -> None:
    lines: List[str] = []
    lines.append("# Jellyfin Organizer Scan Report")
    lines.append("")
    lines.append("- Generated at: {0}".format(report.get("generated_at")))
    lines.append("- Media root: `{0}`".format(report.get("root")))
    lines.append("")

    lines.append("## Libraries")
    lines.append("")
    for library_name, info in report.get("libraries", {}).items():
        counts = info.get("counts", {})
        lines.append("### {0}".format(library_name))
        lines.append("- Path: `{0}`".format(info.get("path")))
        lines.append("- Exists: `{0}`".format(info.get("exists")))
        lines.append("- Root dirs: `{0}`".format(counts.get("root_dir_count")))
        lines.append("- Root files: `{0}`".format(counts.get("root_file_count")))
        lines.append("- Root videos: `{0}`".format(counts.get("root_video_count")))
        lines.append("- Root assets: `{0}`".format(counts.get("root_asset_count")))
        lines.append("- Root others: `{0}`".format(counts.get("root_other_count")))
        if info.get("errors"):
            for err in info["errors"]:
                lines.append("- Error: {0}".format(err))
        lines.append("")

    jelly = report.get("jellyfin", {})
    lines.append("## Jellyfin")
    lines.append("")
    public_info = jelly.get("public_info") or {}
    if public_info:
        lines.append("- Public server: `{0}`".format(public_info.get("ServerName")))
        lines.append("- Version: `{0}`".format(public_info.get("Version")))
    lines.append("- API inventory enabled: `{0}`".format(jelly.get("api_enabled")))
    if jelly.get("api_auth_strategy"):
        lines.append("- API auth strategy: `{0}`".format(jelly.get("api_auth_strategy")))

    attempts = jelly.get("api_auth_attempts") or []
    if attempts:
        lines.append("- API auth attempts:")
        for attempt in attempts:
            if attempt.get("ok"):
                lines.append("  - `{0}`: `ok`".format(attempt.get("strategy")))
            else:
                lines.append(
                    "  - `{0}`: `failed` ({1})".format(
                        attempt.get("strategy"),
                        attempt.get("error") or "unknown error",
                    )
                )

    summary = jelly.get("items_summary") or {}
    if summary:
        lines.append("- API total items: `{0}`".format(summary.get("total_items", 0)))
        lines.append("- API type counts:")
        for item_type, count in sorted((summary.get("type_counts") or {}).items()):
            lines.append("  - `{0}`: `{1}`".format(item_type, count))

    if report.get("warnings"):
        lines.append("")
        lines.append("## Warnings")
        lines.append("")
        for warning in report["warnings"]:
            lines.append("- {0}".format(warning))

    if report.get("errors"):
        lines.append("")
        lines.append("## Errors")
        lines.append("")
        for err in report["errors"]:
            lines.append("- {0}".format(err))

    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def write_markdown_dry_run(path: str, plan: Dict) -> None:
    lines: List[str] = []
    lines.append("# Jellyfin Organizer Dry-Run Plan")
    lines.append("")
    lines.append("- Generated at: {0}".format(plan.get("generated_at")))
    lines.append("- Read-only: `true`")
    lines.append("- Planned move operations: `{0}`".format(len(plan.get("moves", []))))
    lines.append("- Collisions detected: `{0}`".format(len(plan.get("collisions", []))))
    lines.append("- Orphan groups detected: `{0}`".format(len(plan.get("orphans", []))))
    lines.append("")

    lines.append("## Sample Moves")
    lines.append("")
    for move in plan.get("moves", [])[:120]:
        lines.append("- `{0}` -> `{1}`".format(move["source"], move["destination"]))

    if plan.get("collisions"):
        lines.append("")
        lines.append("## Collisions")
        lines.append("")
        for collision in plan["collisions"][:120]:
            lines.append("- `{0}`".format(collision))

    if plan.get("orphans"):
        lines.append("")
        lines.append("## Orphans")
        lines.append("")
        for orphan in plan["orphans"][:120]:
            lines.append("- `{0}`".format(orphan))

    if plan.get("warnings"):
        lines.append("")
        lines.append("## Warnings")
        lines.append("")
        for warning in plan["warnings"]:
            lines.append("- {0}".format(warning))

    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def video_stamp(info):
    # Windows exposes different ctime values through lstat and fstat.
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
            None if os.name == "nt" else info.st_ctime_ns)


def video_digest(path, stamp):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        if video_stamp(os.fstat(stream.fileno())) != stamp:
            raise OSError("Vidéo modifiée avant lecture : " + path)
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
        if video_stamp(os.fstat(stream.fileno())) != stamp or video_stamp(os.lstat(path)) != stamp:
            raise OSError("Vidéo modifiée pendant la lecture : " + path)
    return digest.hexdigest()


def duplicate_review(videos, titles, errors):
    sizes = defaultdict(list)
    for path, stamp in videos.items():
        sizes[stamp[2]].append(path)
    groups = []
    for size, paths in sizes.items():
        if len(paths) < 2:
            continue
        hashes = defaultdict(list)
        for path in sorted(paths):
            try:
                hashes[video_digest(path, videos[path])].append(path)
            except OSError as exc:
                errors.append(str(exc))
        for digest, matches in hashes.items():
            if len(matches) > 1:
                groups.append(dict(paths=matches, sha256=digest, bytes_each=size,
                                   potential_bytes=size * (len(matches)-1)))
    versions = [sorted(paths) for paths in titles.values()
                if len(paths) > 1 and not any(set(paths).issubset(g["paths"]) for g in groups)]
    return dict(videos_checked=len(videos), duplicates=groups, versions=versions,
                potential_bytes=sum(g["potential_bytes"] for g in groups))


def cleanup_report(root, libraries):
    rows, errors = [], []
    videos, seen, titles = {}, set(), defaultdict(list)
    for library in libraries:
        start = os.path.join(root, library)
        if os.path.islink(start):
            errors.append("Lien ignoré : " + start)
            continue
        for folder, dirs, files in os.walk(start, onerror=lambda e: errors.append(str(e))):
            local_videos = {os.path.splitext(f)[0].casefold() for f in files
                      if os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS}
            children = {d.casefold() for d in dirs}
            for name in sorted(dirs + files):
                path = os.path.join(folder, name)
                base, ext = os.path.splitext(name.casefold())
                if name in dirs:
                    if name.startswith(("@", "#", ".")) or os.path.islink(path):
                        dirs.remove(name)
                        continue
                    if ext != ".trickplay":
                        continue
                    dirs.remove(name)
                    if base in local_videos or base in children:
                        continue
                    reason = "Trickplay sans vidéo du même nom"
                    size = None
                else:
                    if ext in VIDEO_EXTENSIONS:
                        try:
                            info = os.lstat(path)
                        except OSError as exc:
                            errors.append(str(exc))
                            continue
                        key = (info.st_dev, info.st_ino) if info.st_ino else path
                        if (not stat.S_ISREG(info.st_mode) or not info.st_size
                                or info.st_nlink > 1 or key in seen):
                            continue
                        seen.add(key)
                        videos[path] = video_stamp(info)
                        if folder == start and library in {"Films", "Dessin Animé", "Animé"}:
                            titles[(library, detect_title_year_from_filename(base))].append(path)
                        continue
                    if name.casefold() in {"thumbs.db", ".ds_store", "ehthumbs.db"}:
                        reason = "Cache système"
                    elif ext in {".tmp", ".part", ".crdownload"}:
                        reason = "Fichier temporaire ou téléchargement en cours"
                    elif (folder == start and library in {"Films", "Dessin Animé", "Animé"}
                          and ext in {".jpg", ".jpeg", ".png", ".webp"} and ART_SUFFIX.search(base)):
                        title = ART_SUFFIX.sub("", base)
                        if base in local_videos or title in local_videos or title in children:
                            continue
                        reason = "Illustration sans vidéo du même nom"
                    else:
                        continue
                    if os.path.islink(path) or not os.path.isfile(path):
                        continue
                    try:
                        size = os.path.getsize(path)
                    except OSError as exc:
                        errors.append(str(exc))
                        continue
                rows.append(dict(path=path, reason=reason, bytes=size))
    audit = duplicate_review(videos, titles, errors)
    for group in audit["duplicates"]:
        rows.insert(0, dict(reason="Doublons SHA-256 · conserver au moins une copie",
                            path="\n".join(group["paths"]), bytes=group["potential_bytes"]))
    for paths in audit["versions"]:
        rows.append(dict(reason="Versions possibles · conserver et comparer",
                         path="\n".join(paths), bytes=None))
    return dict(read_only=True, review=rows, errors=errors, **audit)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Jellyfin organizer (safe-first, read-only by default)")
    parser.add_argument("mode", choices=["scan", "dry-run", "cleanup", "api-check", "apply", "rollback"])
    parser.add_argument("--media-root", default="/volume2/video")
    parser.add_argument("--jellyfin-url", default="http://127.0.0.1:8096")
    parser.add_argument("--config-file", default=os.path.expanduser("~/scripts/jellyfin-organizer/.env"))
    parser.add_argument("--reports-dir", default=os.path.expanduser("~/scripts/jellyfin-organizer/reports"))
    parser.add_argument(
        "--libraries",
        nargs="+",
        default=["Films", "Serie", "Dessin Anim\u00e9", "Anim\u00e9", "Trailers"],
        help="Libraries to scan",
    )
    parser.add_argument("--api-key", default="")
    parser.add_argument("--scan-json", default="")
    parser.add_argument("--dry-run-json", default="")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    cfg_values = load_kv_file(args.config_file)
    if not args.api_key:
        args.api_key = jellyfin_api_key(args.config_file)
    if "JELLYFIN_URL" in cfg_values and args.jellyfin_url == "http://127.0.0.1:8096":
        args.jellyfin_url = cfg_values["JELLYFIN_URL"]
    if "MEDIA_ROOT" in cfg_values and args.media_root == "/volume2/video":
        args.media_root = cfg_values["MEDIA_ROOT"]

    ensure_dir(args.reports_dir)
    timestamp = dt.datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")

    scan_json = args.scan_json or os.path.join(args.reports_dir, "scan-{0}.json".format(timestamp))
    scan_md = os.path.join(args.reports_dir, "scan-{0}.md".format(timestamp))
    dry_json = args.dry_run_json or os.path.join(args.reports_dir, "dry-run-{0}.json".format(timestamp))
    dry_md = os.path.join(args.reports_dir, "dry-run-{0}.md".format(timestamp))

    if args.mode == "scan":
        scan_report = run_scan(args)
        write_json(scan_json, scan_report)
        write_markdown_scan(scan_md, scan_report)
        print("SCAN_JSON={0}".format(scan_json))
        print("SCAN_MD={0}".format(scan_md))
        return 0

    if args.mode == "api-check":
        scan_report = run_scan(args)
        write_json(scan_json, scan_report)
        write_markdown_scan(scan_md, scan_report)
        print("SCAN_JSON={0}".format(scan_json))
        print("SCAN_MD={0}".format(scan_md))
        jelly = scan_report.get("jellyfin", {})
        print("API_ENABLED={0}".format(jelly.get("api_enabled")))
        print("API_AUTH_STRATEGY={0}".format(jelly.get("api_auth_strategy") or ""))
        print("API_AUTH_ATTEMPTS={0}".format(len(jelly.get("api_auth_attempts") or [])))
        print("API_ERRORS={0}".format(len(scan_report.get("errors") or [])))
        return 0

    if args.mode == "cleanup":
        report = cleanup_report(args.media_root, args.libraries)
        prefix = os.path.join(args.reports_dir, "cleanup-" + timestamp)
        write_json(prefix + ".json", report)
        with open(prefix + ".md", "w", encoding="utf-8") as out:
            print("# Nettoyage à examiner\n", file=out)
            print("{} vidéos contrôlées, {} groupes de doublons SHA-256, {} octets potentiels, "
                  "{} groupes de versions possibles.\n".format(report["videos_checked"],
                  len(report["duplicates"]), report["potential_bytes"], len(report["versions"])), file=out)
            print("Aucune suppression. Vérifier les associations et les téléchargements actifs.\n", file=out)
            print("{} éléments à vérifier, {} erreurs de lecture.\n".format(
                len(report["review"]), len(report["errors"])), file=out)
            for error in report["errors"]:
                print("- Erreur : `{}`".format(error), file=out)
            for item in report["review"]:
                print("- {reason} — `{path}`".format(**item), file=out)
        print("CLEANUP_MD=" + prefix + ".md")
        print("REVIEW=", len(report["review"]), "ERRORS=", len(report["errors"]))
        return int(bool(report["errors"]))

    if args.mode == "dry-run":
        scan_report = run_scan(args)
        write_json(scan_json, scan_report)
        write_markdown_scan(scan_md, scan_report)

        plan = build_dry_run_plan(scan_report, args)
        write_json(dry_json, plan)
        write_markdown_dry_run(dry_md, plan)

        print("SCAN_JSON={0}".format(scan_json))
        print("SCAN_MD={0}".format(scan_md))
        print("DRY_JSON={0}".format(dry_json))
        print("DRY_MD={0}".format(dry_md))
        print("DRY_MOVES={0}".format(len(plan.get("moves", []))))
        print("DRY_COLLISIONS={0}".format(len(plan.get("collisions", []))))
        print("DRY_ORPHANS={0}".format(len(plan.get("orphans", []))))
        return 0

    if args.mode in ("apply", "rollback"):
        print("ERROR: '{0}' mode intentionally disabled in this safe-first version.".format(args.mode))
        print("Use 'scan' or 'dry-run' only until explicit validation.")
        return 2

    parser.error("Unsupported mode")
    return 2


if __name__ == "__main__":
    sys.exit(main())


