"""iOS bundle-structure test (secondary, cheap): vendor dynamic frameworks placed in a
synthetic .app folder.

This is NOT a build. Nothing is linked: the app has an Info.plist and no main executable,
so there is no LC_LOAD_DYLIB from the app to the frameworks and no statically linked SDK
code. It measures only what sdklens reads from embedded framework bundles: the framework
name, its Info.plist (bundle id, version), the Objective-C/Swift class names in the
framework's own binary, and its privacy manifest.

  python ios_bundles.py           # download, assemble, scan, print a table
"""

from __future__ import annotations

import json
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from common import ROOT as BENCH
from common import pinned, scan_args

ROOT = BENCH / "ios"

# (registry id, version, url, SHA-256, frameworks to embed)
SDKS = [
    (
        "appsflyer",
        "7.0.4",
        "https://github.com/AppsFlyerSDK/AppsFlyerFramework/releases/download/7.0.4/AppsFlyerLib-Dynamic.xcframework.zip",
        "9d7a2d5e180ab7c59c6629be1b016138469f0cc1c5eb326f1aec321bfaa4d2c2",
        ["AppsFlyerLib"],
    ),
    (
        "adjust",
        "5.8.2",
        "https://github.com/adjust/ios_sdk/releases/download/v5.8.2/AdjustSdk-iOS-Dynamic-5.8.2.framework.zip",
        "64d6de6229f083d4ff6df4f46c515be76d82c3cfb59950d0c63ea62ae03ff954",
        ["AdjustSdk"],
    ),
    (
        "facebook_sdk",
        "19.0.1",
        "https://github.com/meta/facebook-ios-sdk/releases/download/v19.0.1/FBSDKCoreKit-Dynamic_XCFramework.zip",
        "6c7c3792b914e54aa22ae5bf03d6041aa4e32df49819d8e77a157e5ff0f9bcd7",
        ["FBSDKCoreKit"],
    ),
    (
        "facebook_sdk",
        "19.0.1",
        "https://github.com/meta/facebook-ios-sdk/releases/download/v19.0.1/FBSDKCoreKit_Basics-Dynamic_XCFramework.zip",
        "10d8c6e5d1b59e31bc741fa9953911bd478500f3c80d491302c466ff7e2a5204",
        ["FBSDKCoreKit_Basics"],
    ),
    (
        "facebook_sdk",
        "19.0.1",
        "https://github.com/meta/facebook-ios-sdk/releases/download/v19.0.1/FBAEMKit-Dynamic_XCFramework.zip",
        "7fa685b258fbde85b2e381f654627d1f64b6d08f298d56d65f655eee0fce2a81",
        ["FBAEMKit"],
    ),
    (
        "bugsnag",
        "7.1.0",
        "https://github.com/bugsnag/bugsnag-cocoa/releases/download/v7.1.0/Bugsnag.xcframework.zip",
        "131a64d6780ed9adccd7f138ba581130a8e6e429bf41225c5fedbf2011749911",
        ["Bugsnag"],
    ),
    (
        "onesignal",
        "5.8.1",
        "https://github.com/OneSignal/OneSignal-iOS-SDK/releases/download/5.8.1/OneSignalCore.xcframework.zip",
        "a9d71b6f23f01ed21fde79f8019efb28d9a79a2ff3b78e89aaeb4af6fe772643",
        ["OneSignalCore"],
    ),
    (
        "onesignal",
        "5.8.1",
        "https://github.com/OneSignal/OneSignal-iOS-SDK/releases/download/5.8.1/OneSignalFramework.xcframework.zip",
        "fa4be464c4ad2da152a8f4e782c2374b8c18870a0f3946559c03e626360e6066",
        ["OneSignalFramework"],
    ),
]


def fetch(url: str, digest: str) -> Path:
    return pinned(url, digest, ROOT / "dl" / url.rsplit("/", 1)[1])


def device_framework(zip_path: Path, name: str) -> Path | None:
    """Unzip and return the iOS device (arm64, not simulator) slice of NAME.framework."""
    out = ROOT / "unzipped" / zip_path.stem
    if not out.exists():
        # unpack beside it and rename, so a failed unzip is not taken for a finished one
        tmp = out.with_name(out.name + ".part")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        # `unzip` keeps the symlinks some framework zips carry
        subprocess.run(["unzip", "-q", str(zip_path), "-d", str(tmp)], check=True)
        tmp.rename(out)
    cands = [p for p in out.rglob(f"{name}.framework") if p.is_dir()]
    dev = [
        p
        for p in cands
        if "simulator" not in str(p).lower()
        and "maccatalyst" not in str(p).lower()
        and "tvos" not in str(p).lower()
        and "macos" not in str(p).lower()
    ]
    return (dev or cands or [None])[0]


def make_app(name: str, frameworks: list[Path]) -> Path:
    app = ROOT / "apps" / f"{name}.app"
    if app.exists():
        shutil.rmtree(app)
    (app / "Frameworks").mkdir(parents=True)
    with open(app / "Info.plist", "wb") as f:
        plistlib.dump(
            {
                "CFBundleIdentifier": "com.bench.iosapp",
                "CFBundleName": "Bench",
                "CFBundleExecutable": "Bench",
                "CFBundleShortVersionString": "1.0",
                "CFBundleVersion": "1",
                "CFBundlePackageType": "APPL",
            },
            f,
        )
    for fw in frameworks:
        shutil.copytree(fw, app / "Frameworks" / fw.name, symlinks=True)
    return app


def scan(app: Path) -> dict:
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "sdklens",
            "scan",
            *scan_args(),
            str(app),
        ],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return {"error": r.stderr[-800:]}
    return json.loads(r.stdout)


def main():
    by_sdk: dict[str, list[Path]] = {}
    versions = {}
    for sid, ver, url, digest, names in SDKS:
        z = fetch(url, digest)
        for n in names:
            fw = device_framework(z, n)
            if fw is None:
                sys.exit(f"no {n}.framework in {z.name}")
            by_sdk.setdefault(sid, []).append(fw)
        versions[sid] = ver
    rows = []
    apps = {sid: make_app(f"single-{sid}", fws) for sid, fws in by_sdk.items()}
    apps["all"] = make_app("all", [fw for fws in by_sdk.values() for fw in fws])
    results = {}
    for name, app in apps.items():
        doc = scan(app)
        results[name] = doc
        if "error" in doc:
            rows.append([name, "scan error", "", "", "", doc["error"].splitlines()[-1]])
            continue
        found = {f["sdk_id"]: f for f in doc["findings"]}
        expected = [name] if name != "all" else list(by_sdk)
        for sid in expected:
            f = found.get(sid)
            kinds = sorted({e["kind"] for e in f["evidence"]}) if f else []
            rows.append(
                [
                    name,
                    sid,
                    "yes" if f else "NO",
                    f and f["confidence"],
                    f"{f and f['version']} (built {versions[sid]})",
                    ", ".join(kinds),
                ]
            )
        extra = sorted(set(found) - set(expected))
        if extra:
            rows.append([name, "unexpected: " + ", ".join(extra), "", "", "", ""])
        pm = [p.get("bundle") or p.get("path") for p in doc.get("privacy_manifests", [])]
        rows.append([name, "privacy manifests read", len(pm), "", "", ""])
    (ROOT / "results.json").write_text(json.dumps(results, indent=1)[:5_000_000])
    print("| app | SDK | found | confidence | version | evidence kinds |")
    print("|---|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(str(x) for x in r) + " |")
    if any("error" in doc for doc in results.values()):
        sys.exit("some scans failed")


if __name__ == "__main__":
    main()
