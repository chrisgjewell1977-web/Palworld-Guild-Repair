"""Discover Steam worlds and repair each supported world independently."""
from dataclasses import dataclass
from pathlib import Path
import worlds


@dataclass(frozen=True)
class Result:
    path: Path
    name: str = ""
    total: int = 0
    added: int = 0
    backup: Path | None = None
    error: str = ""


def accounts():
    groups = {}
    for path in worlds.discover():
        account = path.parent.parent
        if not worlds.is_link(account):
            groups.setdefault(account.name, []).append(path)
    return groups


def process(paths, library, notify=lambda msg: None):
    """Use only the identities discovered in each file, never another world's data."""
    paths = list(paths)
    if not paths or len({p.parent.parent for p in paths}) != 1:
        raise worlds.SaveError("Select one Steam account at a time.")
    worlds.game_closed()
    results = []
    for i, path in enumerate(paths, 1):
        name = path.parent.name
        total = 0
        try:
            notify(f"Scanning world {i} of {len(paths)}…")
            snapshot = worlds.scan(path, library)
            name = snapshot.name or name
            total = snapshot.counts.total
            if not snapshot.counts.missing:
                results.append(Result(path, name, total))
                continue
            notify(f"Backing up and repairing {name[:40]}…")
            backup = worlds.apply(snapshot, library)
            results.append(Result(path, name, total, snapshot.counts.missing, backup))
        except Exception as exc:
            results.append(Result(path, name, total, error=str(exc) or type(exc).__name__))
    return results
