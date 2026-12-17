"""World selection, read-only checks, full backup, and single-file replacement."""
import contextlib
import csv
from dataclasses import dataclass
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import tempfile

from codec import MAX_BYTES
from guild_format import Report, analyze, repair


class SaveError(ValueError):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    result = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def game_closed():
    if os.name != "nt":
        raise SaveError("Writing saves is supported on Windows only.")
    exe = Path(os.environ["SystemRoot"]) / "System32" / "tasklist.exe"
    result = subprocess.run([str(exe), "/FO", "CSV", "/NH"], capture_output=True,
                            timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    rows = list(csv.reader(result.stdout.decode("mbcs", errors="replace").splitlines()))
    if result.returncode or not any(len(row) >= 5 for row in rows):
        raise SaveError("Could not check whether Palworld is closed. No write attempted.")
    names = [row[0].lower() for row in rows if row]
    if any(re.match(r"^(pal|palworld|palserver)(?:-|\.exe$)", name) for name in names):
        raise SaveError("Exit Palworld and any Palworld server before continuing.")


def saves_folder():
    return Path(os.environ["LOCALAPPDATA"]) / "Pal" / "Saved" / "SaveGames"


def backup_root():
    return Path.home() / "Documents" / "Palworld Guild Repair Backups"


def is_link(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def discover():
    """Limit automatic discovery to Steam's active world folders, excluding backups."""
    found = []
    base = saves_folder()
    if any(is_link(p) for p in (base, base.parent, base.parent.parent) if p.exists()):
        raise SaveError("Linked Steam save directories are unsupported.")
    for path in base.glob("*/*/Level.sav"):
        if path.parent.parent.name.isdigit() and re.fullmatch("[0-9a-fA-F]{32}", path.parent.name):
            with contextlib.suppress(OSError):
                found.append((path.stat().st_mtime, path))
    return [p for _, p in sorted(found, reverse=True)]


def world_path(path):
    path = Path(path).absolute()
    if path.is_dir():
        path = path / "Level.sav"
    if path.name.lower() != "level.sav" or not path.is_file():
        raise SaveError("Choose a Steam world's Level.sav.")
    folder = path.parent
    if any(is_link(p) for p in (path, folder, folder / "Players", folder / "LevelMeta.sav") if p.exists()):
        raise SaveError("Linked files or folders are unsupported.")
    if not (folder / "LevelMeta.sav").is_file() or not (folder / "Players").is_dir():
        raise SaveError("Select the complete world folder with LevelMeta.sav and Players.")
    players = [p for p in (folder / "Players").glob("*.sav") if not p.stem.lower().endswith("_dps")]
    if len(players) != 1 or not re.fullmatch("[0-9a-fA-F]{32}", players[0].stem):
        raise SaveError("Expected exactly one player save. Multiplayer worlds are unsupported.")
    return path.resolve(strict=True)


def player_stem(path):
    return next(p.stem for p in (path.parent / "Players").glob("*.sav") if not p.stem.lower().endswith("_dps"))


def name_of(path, codec):
    """Optional display text. Never use this name to construct a path."""
    meta = path.parent / "LevelMeta.sav"
    if not meta.is_file() or is_link(meta) or meta.stat().st_size > 2**20:
        return ""
    raw = codec.decode(meta.read_bytes())
    key = b"\x0a\0\0\0WorldName\0\x0c\0\0\0StrProperty\0"
    if raw.count(key) != 1:
        return ""
    at = raw.index(key) + len(key) + 9
    n = struct.unpack_from("<i", raw, at)[0]
    if not 1 <= abs(n) <= 256:
        return ""
    end = at + 4 + (n if n > 0 else -2 * n)
    value = raw[at + 4:end].decode("utf-8" if n > 0 else "utf-16-le", errors="replace")
    return "".join(c for c in value if c.isprintable())[:96]


@dataclass(frozen=True)
class Scan:
    path: Path
    digest: str
    counts: Report
    name: str


def scan(path, codec):
    path = world_path(path)
    if path.stat().st_size > MAX_BYTES:
        raise SaveError("The world exceeds this version's size limit.")
    blob = path.read_bytes()
    counts = analyze(codec.decode(blob), player_stem(path))
    name = ""
    with contextlib.suppress(OSError, ValueError, RuntimeError, struct.error):
        name = name_of(path, codec)
    return Scan(path, sha(blob), counts, name)


def inventory(folder):
    files = {}
    for child in folder.iterdir():
        if is_link(child):
            raise SaveError(f"Backup refused a linked path: {child.name}")
        if child.is_dir():
            for name, digest in inventory(child).items():
                files[child.name + "/" + name] = digest
        elif child.is_file():
            files[child.name] = file_hash(child)
        else:
            raise SaveError("Unsupported file in the save folder.")
    return files


def backup(folder, root):
    """Copy all world files, then compare both trees with the original manifest."""
    root = Path(root).resolve()
    if root == folder or folder in root.parents:
        raise SaveError("Backup destination must be outside the save folder.")
    before = inventory(folder)
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S_")
    dest = Path(tempfile.mkdtemp(prefix=stamp, dir=root))
    target = dest / folder.name
    shutil.copytree(folder, target, symlinks=True)
    if inventory(target) != before or inventory(folder) != before:
        raise SaveError("Backup verification failed or the save changed. Scan again.")
    lines = [f"{digest}  {name}\n" for name, digest in sorted(before.items())]
    (dest / "SHA256.txt").write_text("".join(lines), encoding="utf-8")
    return target


def apply(scanned, codec, root=None):
    """Only write a world whose current hash still matches the approved scan."""
    game_closed()
    path = world_path(scanned.path)
    if path != scanned.path or file_hash(path) != scanned.digest:
        raise SaveError("The world changed since scanning. Please scan it again.")
    current = path.read_bytes()
    if sha(current) != scanned.digest:
        raise SaveError("Save changed during reading. Please scan again.")
    raw = codec.decode(current)
    if analyze(raw, player_stem(path)) != scanned.counts:
        raise SaveError("Scan no longer matches the world.")
    if not scanned.counts.missing:
        return None
    corrected = repair(raw)
    expected = Report(scanned.counts.total, scanned.counts.total, 0)
    if analyze(corrected) != expected:
        raise SaveError("Repaired guild membership could not be verified.")
    output = codec.encode(corrected)
    if codec.decode(output) != corrected:
        raise SaveError("Output compression verification failed.")
    saved = backup(path.parent, backup_root() if root is None else root)
    if file_hash(saved / path.name) != scanned.digest:
        raise SaveError("The backup differs from the scanned world. Scan again.")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix="guild-", suffix=".tmp", delete=False) as f:
        staged = Path(f.name)
    try:
        with staged.open("wb") as f:
            f.write(output)
            f.flush()
            os.fsync(f.fileno())
        if staged.read_bytes() != output:
            raise SaveError("Staged save failed verification.")
        game_closed()
        if world_path(path) != path or file_hash(path) != scanned.digest:
            raise SaveError("Save changed during backup. Please scan again.")
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)
    try:
        installed = path.read_bytes()
        if installed != output or codec.decode(installed) != corrected or analyze(corrected) != expected:
            raise SaveError("Installed save differs from the verified result.")
    except Exception as exc:
        raise SaveError(f"Post-write check failed. Keep the game closed. Your backup is {saved}") from exc
    return saved
