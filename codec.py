"""PlM1 container I/O. Fetch and verify the pinned Windows codec on first use."""
import hashlib
import importlib.util
import os
from pathlib import Path
import platform
import struct
import tempfile
import urllib.request

URL = ("https://raw.githubusercontent.com/EternalWraith/PalEdit/"
       "69bae8c5e24eb4f84a539673b06795ba2bf8d156/palworld_save_tools/lib/windows/ooz.pyd")
SHA256 = "50186faf865775c32c267501b7430b8b67147e67cc5406bb28684c22cccbc7c0"
MAX_BYTES = 256 * 1024 * 1024


class CodecError(ValueError):
    pass


def cache_path():
    return Path(os.environ["LOCALAPPDATA"]) / "PalworldGuildRepair" / "codec" / "ooz.pyd"


def load(download=False):
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64") or struct.calcsize("P") != 8:
        raise CodecError("This build supports 64-bit Windows on Intel or AMD PCs.")
    target = cache_path()
    if not target.is_file():
        if not download:
            raise CodecError("The save codec is missing. See the README for setup instructions.")
        with urllib.request.urlopen(URL, timeout=30) as response:
            data = response.read(1024 * 1024)
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise CodecError("The downloaded codec failed SHA-256 verification. It was discarded.")
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
            f.write(data)
        os.replace(f.name, target)
    if target.stat().st_size > 1024 * 1024 or hashlib.sha256(target.read_bytes()).hexdigest() != SHA256:
        raise CodecError(f"Unexpected codec at {target}. Move it out of that folder and try again.")
    spec = importlib.util.spec_from_file_location("ooz", target)
    if spec is None:
        raise CodecError("This Python version cannot load the Windows save codec.")
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    except (ImportError, OSError) as exc:
        raise CodecError("The codec could not load. Check the Microsoft Visual C++ x64 "
                         "runtime described in the README.") from exc
    return Container(module)


class Container:
    def __init__(self, module):
        self.native = module

    def decode(self, blob):
        if len(blob) < 13 or len(blob) > MAX_BYTES:
            raise CodecError("The save is empty, truncated or larger than 256 MiB.")
        plain, packed, tag = struct.unpack_from("<II4s", blob)
        if tag != b"PlM1":
            raise CodecError("Unsupported save format. This release only reads PlM1 worlds.")
        if packed != len(blob) - 12 or not 4 <= plain <= MAX_BYTES:
            raise CodecError("Compressed size mismatch or unsupported world size.")
        raw = self.native.decompress(blob[12:], plain)
        if len(raw) != plain or not raw.startswith(b"GVAS"):
            raise CodecError("Invalid or incomplete GVAS data.")
        return bytes(raw)

    def encode(self, raw):
        if len(raw) > MAX_BYTES:
            raise CodecError("Repaired world exceeds the 256 MiB limit.")
        packed = self.native.compress(8, 4, raw, len(raw))
        blob = struct.pack("<II4s", len(raw), len(packed), b"PlM1") + packed
        if self.decode(blob) != raw:
            raise CodecError("Compression did not round-trip exactly.")
        return blob
