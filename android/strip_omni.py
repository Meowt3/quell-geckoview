#!/usr/bin/env python3
"""
Safely strips non-user-facing bloat from GeckoView's omni.ja into build/omni.ja
without modifying the original AAR archive.

Preserves 100% of browser features:
- Web rendering, WebRTC, mic/camera, WebAuthn, DRM, HLS/media, PDF.js, WebExtensions
- en-US, en-GB, and ru locales & hyphenation dictionaries
- Extension auto-updates and core GeckoView startup/actors

Removes only unused bloat:
- chrome/devtools/ (desktop remote inspector)
- chrome/remote/ (Marionette / WebDriver-BiDi test server)
- Mozilla local ML / Translations / CLD2 (Quell has no UI for them)
- 96 unused locales in localization/ and chrome/ + 44 unused hyphenation dicts
- amGleanDaily update-timer registration in components/components.manifest
"""

import hashlib
import os
import struct
import sys
import zipfile
import zlib

KEEP_LOCALES = {"en-US", "en-GB", "ru"}
KEEP_HYPH = {"hyphenation/hyph_en_US.dic", "hyphenation/hyph_ru.dic"}
CHROME_NON_LOCALE_DIRS = {"toolkit", "devtools", "pdfjs", "remote", "geckoview", "chrome.manifest"}


def parse_mozilla_jar(data: bytes):
    eocd_pos = data.rfind(b"PK\x05\x06")
    if eocd_pos == -1:
        raise ValueError("Invalid omni.ja: EOCD not found")
    _, _, _, _, total_entries, _, cd_offset, _ = struct.unpack(
        "<4sHHHHIIH", data[eocd_pos : eocd_pos + 22]
    )
    entries = []
    pos = cd_offset
    for _ in range(total_entries):
        if data[pos : pos + 4] != b"PK\x01\x02":
            raise ValueError(f"Bad central directory signature at {pos}")
        (
            _vm,
            _vn,
            _flag,
            comp_method,
            _mt,
            _md,
            _crc,
            comp_size,
            uncomp_size,
            name_len,
            extra_len,
            comm_len,
            _ds,
            _ia,
            _ea,
            lfh_offset,
        ) = struct.unpack("<HHHHHHIIIHHHHHII", data[pos + 4 : pos + 46])
        name = data[pos + 46 : pos + 46 + name_len].decode("utf-8", errors="replace")
        entries.append((name, comp_method, comp_size, uncomp_size, lfh_offset))
        pos += 46 + name_len + extra_len + comm_len
    return entries


def read_entry(data: bytes, entry) -> bytes:
    _name, method, csize, _usize, lfh = entry
    if data[lfh : lfh + 4] != b"PK\x03\x04":
        raise ValueError(f"Bad local file header at {lfh}")
    nlen, elen = struct.unpack("<HH", data[lfh + 26 : lfh + 30])
    start = lfh + 30 + nlen + elen
    raw = data[start : start + csize]
    if method == 0:
        return raw
    if method == 8:
        return zlib.decompress(raw, -15)
    raise ValueError(f"Unsupported compression method {method}")


def should_drop(name: str) -> bool:
    if name.startswith("chrome/devtools/"):
        return True
    if name.startswith("chrome/remote/"):
        return True
    if name.startswith("moz-src/toolkit/components/translations/"):
        return True
    if name.startswith("chrome/toolkit/content/global/ml/"):
        return True
    if name.startswith("chrome/toolkit/content/global/translations/"):
        return True
    if name.startswith("actors/Translations") or name.startswith("actors/AboutTranslations"):
        return True
    if name.startswith("localization/"):
        parts = name.split("/")
        if len(parts) >= 2 and parts[1] not in KEEP_LOCALES:
            return True
    if name.startswith("chrome/"):
        parts = name.split("/")
        if len(parts) >= 2 and parts[1] not in CHROME_NON_LOCALE_DIRS and parts[1] not in KEEP_LOCALES:
            return True
    if name.startswith("hyphenation/") and name not in KEEP_HYPH:
        return True
    return False


def filter_chrome_manifest(raw: bytes) -> bytes:
    kept_lines = []
    for line in raw.decode("utf-8", errors="replace").splitlines(keepends=True):
        s = line.strip()
        if s.startswith("content devtools ") or s.startswith("content devtools-jsonview-styles "):
            continue
        if s.startswith("content remote "):
            continue
        if s.startswith("locale "):
            parts = s.split()
            if len(parts) >= 3 and parts[2] not in KEEP_LOCALES:
                continue
        kept_lines.append(line)
    return "".join(kept_lines).encode("utf-8")


def filter_components_manifest(raw: bytes) -> bytes:
    kept_lines = []
    for line in raw.decode("utf-8", errors="replace").splitlines(keepends=True):
        if "amGleanDaily" in line or "glean-daily-ping" in line:
            continue
        kept_lines.append(line)
    return "".join(kept_lines).encode("utf-8")


def main() -> int:
    if len(sys.argv) != 3:
        print(f"Usage: {sys.argv[0]} <src_omni.ja> <dst_omni.ja>", file=sys.stderr)
        return 2

    src, dst = sys.argv[1], sys.argv[2]
    stamp_path = dst + ".stamp"
    script_hash = hashlib.sha256(open(__file__, "rb").read()).hexdigest()[:16]
    src_stat = os.stat(src)
    expected_stamp = f"{src_stat.st_size}:{src_stat.st_mtime_ns}:{script_hash}"
    if os.path.isfile(dst) and os.path.isfile(stamp_path):
        if open(stamp_path, "r").read().strip() == expected_stamp:
            print(f"strip_omni: cached {dst} ({os.path.getsize(dst)/1024/1024:.2f} MiB)")
            return 0

    data = open(src, "rb").read()
    entries = parse_mozilla_jar(data)

    kept = 0
    dropped = 0
    dropped_uncomp = 0
    tmp = dst + ".tmp"
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        for entry in entries:
            name, _m, _cs, usize, _lfh = entry
            if should_drop(name):
                dropped += 1
                dropped_uncomp += usize
                continue
            payload = read_entry(data, entry)
            if name == "chrome/chrome.manifest":
                payload = filter_chrome_manifest(payload)
            elif name == "components/components.manifest":
                payload = filter_components_manifest(payload)
            zi = zipfile.ZipInfo(name, date_time=(2025, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(zi, payload, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
            kept += 1

    os.replace(tmp, dst)
    with open(stamp_path, "w") as f:
        f.write(expected_stamp + "\n")
    src_mb = len(data) / 1024 / 1024
    dst_mb = os.path.getsize(dst) / 1024 / 1024
    print(
        f"strip_omni: {src_mb:.2f} MiB -> {dst_mb:.2f} MiB "
        f"(kept={kept}, dropped={dropped}, saved_uncomp={dropped_uncomp/1024/1024:.2f} MiB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
