"""Remove empty former episode directories only after a completed series run."""
import errno
import fcntl
import json
import re
import sys
import time
from pathlib import Path

import batches as b


def cleanup(state):
    b.require(state["phase"] == "finished", "Run not complete")
    candidates = set()
    protected = set()
    for key in state["jobs"]:
        b.require(re.fullmatch("[0-9a-f]{32}", key), "Invalid job")
        job = json.loads((b.STATE / ("lot-" + key + ".json")).read_text())
        if job["state"] != "verified":
            continue
        for row in job["rows"]:
            protected.add(Path(row["target"]))
            if b.destination(row).is_file():
                candidates.update(b.episode_parents(row))
    removed = []
    for folder in sorted(candidates - protected, key=lambda p: -len(p.parts)):
        if folder.is_symlink() or folder.resolve() != folder:
            continue
        try:
            folder.rmdir()
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ENOTEMPTY, errno.EEXIST):
                print("Skipped", folder, exc, flush=True)
        else:
            removed.append(str(folder))
            print("Removed", folder, flush=True)
    return removed


if __name__ == "__main__":
    status = Path(sys.argv[1])
    while True:
        state = json.loads(status.read_text())
        if state["phase"] == "stopped":
            sys.exit("Run stopped, cleanup skipped")
        if state["phase"] == "finished":
            with (b.STATE / "operation.lock").open() as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                removed = cleanup(json.loads(status.read_text()))
                status.with_suffix(".empty.json").write_text(json.dumps(removed))
                print("Removed directories:", len(removed))
            break
        time.sleep(30)
