#!/usr/bin/env bash
set -euo pipefail

# Build custom debloated GeckoView Lite (arm64-v8a) AAR for Quell Browser.
# Requirements: Linux x86_64, 16+ GB RAM, 50+ GB free disk space, Python 3, curl, tar, xz.
#
# Usage:
#   FIREFOX_VERSION=162.0.2 ./geckoview-custom/build-local.sh
#   # Or specify an existing checkout:
#   MOZ_SRC_DIR=/path/to/firefox ./geckoview-custom/build-local.sh

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
OUT_DIR="${OUT_DIR:-$ROOT_DIR/out-geckoview}"
WORK_DIR="${WORK_DIR:-$ROOT_DIR/.gecko-work}"
FIREFOX_VERSION="${FIREFOX_VERSION:-162.0.2}"
STRIP_OMNI="${STRIP_OMNI:-1}"

mkdir -p "$OUT_DIR" "$WORK_DIR"

if [ -n "${MOZ_SRC_DIR:-}" ] && [ -d "$MOZ_SRC_DIR" ]; then
  SRC_DIR="$MOZ_SRC_DIR"
  echo "=== [1/6] Using existing Gecko source tree: $SRC_DIR ==="
else
  TARBALL="$WORK_DIR/firefox-${FIREFOX_VERSION}.source.tar.xz"
  TAR_URL="${FIREFOX_TARBALL_URL:-https://archive.mozilla.org/pub/firefox/releases/${FIREFOX_VERSION}/source/firefox-${FIREFOX_VERSION}.source.tar.xz}"
  echo "=== [1/6] Downloading Firefox ${FIREFOX_VERSION} source tarball ==="
  if [ ! -f "$TARBALL" ]; then
    curl -fL --retry 3 --retry-delay 5 "$TAR_URL" -o "${TARBALL}.tmp"
    mv "${TARBALL}.tmp" "$TARBALL"
  fi
  SRC_DIR="$WORK_DIR/firefox-${FIREFOX_VERSION}"
  if [ ! -d "$SRC_DIR" ]; then
    echo "Extracting tarball into $WORK_DIR..."
    tar -xf "$TARBALL" -C "$WORK_DIR"
    # Handle tarball root naming differences (e.g. firefox-140.0 vs firefox-140.0b1)
    if [ ! -d "$SRC_DIR" ]; then
      SRC_DIR="$(find "$WORK_DIR" -maxdepth 1 -mindepth 1 -type d -name 'firefox*' | head -n 1)"
    fi
  fi
  rm -f "$TARBALL"
fi

echo "=== [2/6] Applying Quell mozconfig and debloat patches ==="
cp "$SCRIPT_DIR/mozconfig" "$SRC_DIR/mozconfig"
python3 "$SCRIPT_DIR/patch-gecko.py" "$SRC_DIR"

echo "=== [3/6] Bootstrapping Mozilla Android toolchain (NDK/SDK/Rust/Clang) ==="
cd "$SRC_DIR"
# Clear stale CI runner env vars (e.g. deleted /usr/local/lib/android) so mach uses ~/.mozbuild
unset ANDROID_HOME ANDROID_SDK_ROOT ANDROID_NDK ANDROID_NDK_HOME ANDROID_NDK_ROOT ANDROID_NDK_LATEST_HOME
export MOZCONFIG="$SRC_DIR/mozconfig"
export PATH="$HOME/.cargo/bin:$PATH"
./mach --no-interactive bootstrap --application-choice="GeckoView/Firefox for Android" --no-system-changes || \
  ./mach --no-interactive bootstrap --application-choice=mobile_android --no-system-changes || \
  ./mach --no-interactive bootstrap --application-choice="GeckoView/Firefox for Android"

echo "=== [4/6] Building & packaging GeckoView Lite (arm64-v8a) ==="
# Fallback: pin bootstrapped NDK/SDK paths explicitly if configure cannot locate them
NDK_DIR="$(ls -d "$HOME"/.mozbuild/android-ndk-r* 2>/dev/null | sort -V | tail -n 1 || true)"
SDK_DIR="$(ls -d "$HOME"/.mozbuild/android-sdk-linux "$HOME"/.mozbuild/android-sdk 2>/dev/null | head -n 1 || true)"
if [ -n "$NDK_DIR" ] && ! grep -q -- '--with-android-ndk' "$MOZCONFIG"; then
  echo "ac_add_options --with-android-ndk=\"$NDK_DIR\"" >> "$MOZCONFIG"
fi
if [ -n "$SDK_DIR" ] && ! grep -q -- '--with-android-sdk' "$MOZCONFIG"; then
  echo "ac_add_options --with-android-sdk=\"$SDK_DIR\"" >> "$MOZCONFIG"
fi
echo "NDK=${NDK_DIR:-<auto-bootstrap>} SDK=${SDK_DIR:-<auto-bootstrap>}"
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-$(nproc)}"
./mach build -j"$(nproc)"
./mach package
./mach android archive-geckoview

echo "=== [5/6] Locating & post-processing generated AAR ==="
AAR_RAW="$(python3 - "$SRC_DIR/obj-quell-arm64" <<'PY'
import os, sys, zipfile

root = sys.argv[1]
candidates = []
for dirpath, _, files in os.walk(root):
    for fn in files:
        if not fn.endswith(".aar"):
            continue
        low = fn.lower()
        if any(skip in low for skip in ("javadoc", "sources", "test", "withoutgeckobinaries")):
            continue
        full = os.path.join(dirpath, fn)
        try:
            with zipfile.ZipFile(full, "r") as zf:
                names = set(zf.namelist())
                if "jni/arm64-v8a/libxul.so" not in names or "assets/omni.ja" not in names:
                    continue
        except Exception:
            continue
        # Prefer release > withGeckoBinaries > lite > largest
        score = (
            1 if "release" in low else 0,
            1 if "arm64-v8a" in low or "withgeckobinaries" in low else 0,
            1 if "lite" in low else 0,
            os.path.getsize(full),
        )
        candidates.append((score, full))

if not candidates:
    sys.exit(1)
candidates.sort(reverse=True)
for sc, p in candidates:
    print(f"CANDIDATE {sc}: {p}", file=sys.stderr)
print(candidates[0][1])
PY
)"
if [ -z "$AAR_RAW" ] || [ ! -f "$AAR_RAW" ]; then
  echo "ERROR: Built GeckoView AAR with libxul.so not found under obj-quell-arm64!" >&2
  find "$SRC_DIR/obj-quell-arm64" -name '*.aar' -ls >&2 || true
  exit 1
fi
echo "Selected AAR: $AAR_RAW ($(ls -lh "$AAR_RAW" | awk '{print $5}'))"

FINAL_AAR="$OUT_DIR/geckoview-quell-arm64-v8a-${FIREFOX_VERSION}.aar"
if [ "$STRIP_OMNI" = "1" ] && [ -f "$ROOT_DIR/android/strip_omni.py" ]; then
  echo "Repacking AAR with stripped omni.ja..."
  python3 - "$AAR_RAW" "$FINAL_AAR" "$ROOT_DIR/android/strip_omni.py" <<'PY'
import os, subprocess, sys, tempfile, zipfile

src_aar, dst_aar, strip_py = sys.argv[1:4]
with tempfile.TemporaryDirectory() as td:
    with zipfile.ZipFile(src_aar, "r") as zin, zipfile.ZipFile(dst_aar, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zout:
        for info in zin.infolist():
            if info.filename == "assets/omni.ja":
                raw_omni = os.path.join(td, "omni.raw.ja")
                out_omni = os.path.join(td, "omni.stripped.ja")
                with open(raw_omni, "wb") as f:
                    f.write(zin.read(info.filename))
                subprocess.check_call([sys.executable, strip_py, raw_omni, out_omni])
                zout.write(out_omni, "assets/omni.ja", compress_type=zipfile.ZIP_STORED)
            else:
                zout.writestr(info, zin.read(info.filename))
PY
else
  cp "$AAR_RAW" "$FINAL_AAR"
fi

echo "=== [6/6] Verifying custom AAR integrity ==="
python3 - "$FINAL_AAR" <<'PY'
import sys, zipfile
aar = sys.argv[1]
with zipfile.ZipFile(aar, "r") as zf:
    names = set(zf.namelist())
    assert "jni/arm64-v8a/libxul.so" in names, "Missing libxul.so"
    assert "assets/omni.ja" in names, "Missing assets/omni.ja"
    assert "classes.jar" in names, "Missing classes.jar"
    for forbidden in ("jni/arm64-v8a/libcrashhelper.so", "jni/arm64-v8a/libcrashtools.so"):
        assert forbidden not in names, f"Unexpected crash lib still present: {forbidden}"
    jar_bytes = zf.read("classes.jar")
    assert b"WebAuthnTokenManager" in jar_bytes, "Missing WebAuthn support"
    assert b"GeckoHlsPlayer" in jar_bytes, "Missing HLS media player"
    xul_mb = zf.getinfo("jni/arm64-v8a/libxul.so").file_size / (1024 * 1024)
    omni_mb = zf.getinfo("assets/omni.ja").file_size / (1024 * 1024)
print(f"VERIFIED OK: {aar} (libxul.so={xul_mb:.2f} MiB, omni.ja={omni_mb:.2f} MiB)")
PY

(cd "$OUT_DIR" && sha256sum "$(basename "$FINAL_AAR")" > SHA256SUMS.txt)
ls -lh "$FINAL_AAR"
cat "$OUT_DIR/SHA256SUMS.txt"
