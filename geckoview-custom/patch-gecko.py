#!/usr/bin/env python3
"""
Applies Quell Browser's safe debloat patches to a Firefox/Gecko source tree
before building custom GeckoView Lite (arm64-v8a).

Strict invariants:
- Keeps microphone, camera, WebRTC, WebAuthn/Passkeys, Widevine DRM, HLS, PDF.js,
  WebExtensions, and extension auto-updates (extensions.update.enabled) 100% intact.
- Only disables telemetry, Glean daily pings, local ML/AI/translations, duplicate
  Mozilla FormAutofill/LoginManager, captive/connectivity pings, and unused Push WS.
"""

import os
import sys

QUELL_MARKER = "// === QUELL CUSTOM GECKOVIEW DEBLOAT ==="

QUELL_PREFS_BLOCK = f"""
{QUELL_MARKER}
pref("browser.ml.enable", false);
pref("browser.ml.llama.hwInference", false);
pref("browser.pageextractor.googledocs.enabled", false);
pref("browser.pageextractor.youtube.enabled", false);
pref("browser.translations.enable", false);
pref("browser.translations.automaticallyPopup", false);
pref("browser.ipProtection.enabled", false);
pref("browser.sessionstore.resume_from_crash", false);
pref("captchadetection.actor.enabled", false);
pref("captivedetect.maxRetryCount", 0);
pref("datareporting.healthreport.uploadEnabled", false);
pref("datareporting.policy.dataSubmissionEnabled", false);
pref("dom.push.connection.enabled", false);
pref("extensions.formautofill.addresses.enabled", false);
pref("extensions.formautofill.addresses.capture.enabled", false);
pref("extensions.formautofill.creditCards.enabled", false);
pref("extensions.formautofill.creditCards.heuristics.mode", 0);
pref("extensions.formautofill.heuristics.detectDynamicFormChanges", false);
pref("extensions.formautofill.heuristics.captureOnPageNavigation", false);
pref("extensions.formautofill.heuristics.captureOnFormRemoval", false);
pref("extensions.getAddons.cache.enabled", false);
pref("extensions.systemAddon.update.enabled", false);
pref("network.connectivity-service.enabled", false);
pref("network.ohttp.configURL", "");
pref("network.ohttp.relayURL", "");
pref("network.tickle-wifi.enabled", false);
pref("signon.autofillForms", false);
pref("signon.backup.enabled", false);
pref("signon.capture.inputChanges.enabled", false);
pref("signon.formRemovalCapture.enabled", false);
pref("signon.formlessCapture.enabled", false);
pref("signon.generation.enabled", false);
pref("toolkit.shopping.ohttpConfigURL", "");
pref("toolkit.shopping.ohttpRelayURL", "");
pref("toolkit.telemetry.dap.helper.url", "");
pref("toolkit.telemetry.dap.leader.url", "");
pref("toolkit.telemetry.enabled", false);
pref("toolkit.telemetry.unified", false);
pref("toolkit.telemetry.user_characteristics_ping.opt-out", true);
"""


def patch_geckoview_prefs(src_dir: str) -> None:
    candidates = [
        os.path.join(src_dir, "mobile", "android", "app", "geckoview-prefs.js"),
        os.path.join(src_dir, "mobile", "android", "geckoview", "src", "main", "assets", "geckoview-prefs.js"),
    ]
    target = next((p for p in candidates if os.path.isfile(p)), None)
    if not target:
        print("WARN: geckoview-prefs.js not found; skipping prefs patch", file=sys.stderr)
        return
    txt = open(target, "r", encoding="utf-8").read()
    if QUELL_MARKER in txt:
        print(f"Already patched: {target}")
        return
    with open(target, "a", encoding="utf-8") as f:
        f.write("\n" + QUELL_PREFS_BLOCK)
    print(f"Patched prefs: {target}")


def patch_glean_daily_manifest(src_dir: str) -> None:
    manifest_paths = [
        os.path.join(src_dir, "toolkit", "mozapps", "extensions", "extensions.manifest"),
        os.path.join(src_dir, "toolkit", "mozapps", "extensions", "AddonManager.manifest"),
    ]
    for path in manifest_paths:
        if not os.path.isfile(path):
            continue
        lines = open(path, "r", encoding="utf-8").readlines()
        new_lines = [l for l in lines if "amGleanDaily" not in l and "glean-daily-ping" not in l]
        if len(new_lines) != len(lines):
            with open(path, "w", encoding="utf-8") as f:
                f.writelines(new_lines)
            print(f"Stripped amGleanDaily from: {path}")


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Usage: {sys.argv[0]} <firefox-source-dir>", file=sys.stderr)
        return 2
    src_dir = sys.argv[1]
    if not os.path.isdir(src_dir):
        print(f"ERROR: source dir not found: {src_dir}", file=sys.stderr)
        return 1
    patch_geckoview_prefs(src_dir)
    # Note: do NOT empty extensions.manifest here (package-manifest.in requires
    # bin/components/extensions.manifest to be non-empty during stage-package);
    # amGleanDaily is cleanly stripped from the packaged omni.ja by strip_omni.py.
    print("Quell GeckoView source patching complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
