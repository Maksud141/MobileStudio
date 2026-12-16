#!/usr/bin/env python3
"""MobileStudio Play36: repackage toolchain ELF files as jniLibs lib*.so.

At targetSdk 29+ Android forbids exec()/dlopen of files in writable app
storage (W^X). Files shipped in jniLibs are extracted by the installer to
nativeLibraryDir (read-only) and may exec. This script scans the downloaded
on-device asset archives for arm64 ELF files, copies each unique one to
app/src/play/jniLibs/arm64-v8a/lib<name>.so, and writes a JSON map asset
(play36-native-map.json) of runtime path -> lib name. At runtime
Play36NativeLinker replaces each extracted prefix file with a symlink into
nativeLibraryDir. See hidden_files/target36-feasibility.md in the goal dir.

Runtime path roots (relative to Environment.DEFAULT_ROOT = files/):
  bootstrap.zip            -> usr/<entry>          (entries relative to $PREFIX)
  android-sdk.zip          -> home/android-sdk/<entry>
  gradle-*-bin.zip         -> home/.cg/gradle-dists/<entry>
Other archives are scanned for ELF files too but get no runtime path
(libs still packaged; e.g. plugin artifacts) unless a root is known.

Usage:
  prepare_play_jnilibs.py [--assets-dir assets] [--jnilibs-dir DIR]
                          [--map-asset FILE] [--dry-run]
--dry-run lists what would be packaged and writes nothing; with no assets
present it still exits 0 after reporting that (testable in a bare checkout).
Identical ELF content is packaged once; name collisions between different
contents get a deterministic content-hash suffix.
"""
import argparse
import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ELF_MAGIC = b"\x7fELF"
EM_AARCH64 = 183

ROOTS = [
    ("bootstrap.zip", "usr"),
    ("android-sdk.zip", "home/android-sdk"),
]


def runtime_root(archive_name: str):
    for suffix, root in ROOTS:
        if archive_name.endswith(suffix):
            return root
    if re.search(r"gradle-.*-bin\.zip$", archive_name):
        return "home/.cg/gradle-dists"
    return None


def is_arm64_elf(data: bytes) -> bool:
    return (
        len(data) > 20
        and data[:4] == ELF_MAGIC
        and data[4] == 2  # ELFCLASS64
        and int.from_bytes(data[18:20], "little") == EM_AARCH64
    )


def base_lib_name(path: str) -> str:
    # MobileStudio: prefix every toolchain lib with libms_ so it can never
    # shadow an app JNI library of the same name in nativeLibraryDir.
    # Proven collision in the 261214024 bundle: the toolchain brotli
    # library packaged as libbrotli.so replaced brotli4j's JNI libbrotli.so
    # (no Java_* symbols), breaking Brotli4jLoader at startup/setup.
    # Runtime exec/dlopen still works: Play36NativeLinker symlinks the
    # prefix paths (the names DT_NEEDED lookup uses) to these files.
    stem = re.sub(r"[^A-Za-z0-9_]", "_", Path(path).name)
    if stem.startswith("lib") and stem.endswith("_so"):
        return "libms_" + stem[3:-3] + ".so"
    if stem.endswith("_so"):
        return "libms_" + stem[:-3] + ".so"
    return "libms_" + stem + ".so"


# The prebuilt bootstrap/toolchain ELF files were compiled for the upstream
# applicationId (org.appdevforall.codeonthego): RPATHs and embedded prefix
# paths hardcode /data/data/<upstream>/files/usr. MobileStudio's
# applicationId is com.maksud.mobilestudio, so an unrelocated jniLibs copy
# (e.g. libms_bash.so) cannot find its libraries at runtime and the
# bootstrap second stage dies. Rewrite the old prefix to ours, padded with
# extra slashes to the exact same byte length so no ELF offsets shift;
# "//" in a path resolves identically. Mirrors TerminalInstaller.
OLD_PREFIX = b"/data/data/org.appdevforall.codeonthego"
NEW_PREFIX = b"/data/data/com.maksud.mobilestudio"
NEW_PREFIX_PADDED = NEW_PREFIX + b"/" * (len(OLD_PREFIX) - len(NEW_PREFIX))


def relocate_elf(data: bytes) -> bytes:
    return data.replace(OLD_PREFIX, NEW_PREFIX_PADDED)


def iter_members(zf: zipfile.ZipFile):
    for info in zf.infolist():
        if info.is_dir():
            continue
        # Zip entries may be symlinks (unix mode); the real file is packaged
        # under its own path, and the runtime symlink phase recreates links.
        if (info.external_attr >> 16) & 0o170000 == 0o120000:
            continue
        yield info.filename, zf.read(info.filename)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--assets-dir", default="assets")
    ap.add_argument("--jnilibs-dir", default="app/src/play/jniLibs/arm64-v8a")
    ap.add_argument("--map-asset", default="app/src/play/assets/play36-native-map.json")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    assets_dir = Path(args.assets_dir)
    archives = sorted(
        p for p in assets_dir.rglob("*")
        if p.name.endswith((".zip", ".zip.br")) and "v7" not in p.parts
    ) if assets_dir.is_dir() else []
    if not archives:
        print(f"no asset archives under {assets_dir} (run assetsDownloadRelease first)")
        return 0 if args.dry_run else 1

    by_hash = {}      # sha256 -> lib name
    taken = {}        # lib name -> sha256
    links = []        # {"target": runtime path, "lib": lib name}
    payloads = {}     # lib name -> bytes
    for archive in archives:
        raw = archive.read_bytes()
        if not raw:  # zero-byte placeholder in a bare checkout
            print(f"skip empty {archive}")
            continue
        if archive.name.endswith(".br"):
            import brotli  # pip install brotli (CI step)
            try:
                raw = brotli.decompress(raw)
            except brotli.error:
                print(f"skip undecodable {archive}")
                continue
        if not zipfile.is_zipfile(io.BytesIO(raw)):
            print(f"skip non-zip {archive}")
            continue
        root = runtime_root(archive.name.removesuffix(".br"))
        for entry, data in iter_members(zipfile.ZipFile(io.BytesIO(raw))):
            if not is_arm64_elf(data):
                continue
            data = relocate_elf(data)
            digest = hashlib.sha256(data).hexdigest()
            if digest not in by_hash:
                name = base_lib_name(entry)
                if name in taken:  # different content, same base name
                    name = f"{name[:-3]}_{digest[:8]}.so"
                taken[name] = digest
                by_hash[digest] = name
                payloads[name] = data
            if root:
                links.append({"target": f"{root}/{entry}", "lib": by_hash[digest]})

    links.sort(key=lambda item: item["target"])
    total = sum(len(d) for d in payloads.values())
    print(f"{len(payloads)} unique arm64 ELF files, {total/1e6:.1f} MB, "
          f"{len(links)} runtime links")
    for key in ("usr/bin/bash", "usr/bin/login", "bin/java", "aapt2"):
        hits = [l["lib"] for l in links if l["target"].endswith(key)]
        print(f"  {key}: {hits or 'MISSING'}")
    if args.dry_run:
        for name in sorted(payloads):
            print(f"  would package {name} ({len(payloads[name])} bytes)")
        return 0

    out_dir = Path(args.jnilibs_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob("lib*.so"):
        stale.unlink()
    for name, data in payloads.items():
        (out_dir / name).write_bytes(data)
    map_path = Path(args.map_asset)
    map_path.parent.mkdir(parents=True, exist_ok=True)
    map_path.write_text(json.dumps({"version": 1, "links": links}, indent=1))
    print(f"wrote {out_dir} and {map_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
