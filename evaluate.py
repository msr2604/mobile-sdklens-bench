"""Score sdklens on the synthetic APKs that build.py made.

  python evaluate.py scan       # sdklens batch over apks/ -> results/
  python evaluate.py source     # scans with a synthetic gradle.lockfile (binary+source)
  python evaluate.py exodus     # Exodus-style class-regex detection (needs trackers.json)
  python evaluate.py report     # tables -> results/summary.json and results/tables.md

Ground truth per APK (truth.json):
- declared: the SDKs the app was built with (its `sdks`), each called from app code;
- transitive: SDKs that the declared ones bring along, listed by hand in in_build.toml. They
  are in the build, but R8 may remove them when the app does not use them, so they count neither
  as false positives when found nor as misses when not found; their detection rate is reported
  apart.
A finding outside declared+transitive is a false positive. The sdklens registry is never asked
what is in an app.

`report` stops when an app is missing or when scans were made with different versions of
sdklens or its registry, because the rates would be wrong.
"""

from __future__ import annotations

import argparse
import functools
import io
import json
import math
import re
import shutil
import struct
import subprocess
import sys
import tomllib
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from sdklens.registry import load

import build
from common import HERE, REGISTRY_ROOT, ROOT, BenchError, scan_args, sha256

APKS = ROOT / "apks"
RESULTS = ROOT / "results"
SDKLENS = [sys.executable, "-m", "sdklens"]
LEVELS = ("high", "medium", "low")

# Exodus tracker names for the registry SDKs in this benchmark (evaluation only; the
# signatures themselves are read at run time from the local trackers.json and never stored).
EXODUS_NAMES = {
    "iab_open_measurement": ["IAB Open Measurement"],
    "google_mobile_ads": ["Google AdMob"],
    "firebase_analytics": ["Google Firebase Analytics"],
    "firebase_crashlytics": ["Google CrashLytics"],
    "facebook_sdk": ["Facebook Analytics", "Facebook Login", "Facebook Share"],
    "appsflyer": ["AppsFlyer"],
    "adjust": ["Adjust"],
    "applovin": ["AppLovin (MAX and SparkLabs)"],
    "unity_ads": ["Unity3d Ads"],
    "ironsource": ["ironSource"],
    "sentry": ["Sentry"],
    "amplitude": ["Amplitude"],
    "mixpanel": ["MixPanel"],
    "onesignal": ["OneSignal"],
    "branch": ["Branch"],
    "bugsnag": ["Bugsnag"],
    "datadog_rum": ["Datadog"],
    "yandex_mobile_ads": ["Yandex Ad"],
    "yandex_appmetrica": ["AppMetrica"],
    "mytarget": ["myTarget"],
    "mytracker": ["myTracker"],
    "vk_sdk": ["VKontakte SDK"],
    "pangle": ["Pangle"],
    "mintegral": ["Mintegral"],
    "huawei_hms_core": ["Huawei Mobile Services (HMS) Core"],
    "jpush": ["JiGuang Aurora Mobile JPush"],
    "umeng": ["Umeng Analytics", "Umeng Push", "Umeng Social", "Umeng"],
    "getui": ["Getui"],
    "tencent_bugly": ["Bugly"],
    "tencent_gdt": ["Tencent ads", "GDT"],
    "liftoff_vungle": ["Vungle"],
    "inmobi": ["Inmobi"],
    "clevertap": ["CleverTap"],
    "braze": ["Braze (formerly Appboy)"],
    "posthog": ["PostHog"],
    "microsoft_app_center": [
        "Microsoft Visual Studio App Center Analytics",
        "Microsoft Visual Studio App Center Crashes",
    ],
    "microsoft_clarity": ["Microsoft Clarity"],
    "kochava": ["Kochava"],
    "chartboost": ["ChartBoost"],
    "countly": ["Countly"],
    "new_relic": ["New Relic"],
    "pushwoosh": ["Pushwoosh"],
    "revenuecat": ["RevenueCat"],
    "flurry": ["Flurry"],
    "airship": ["Urbanairship"],
    "instabug": ["Instabug"],
    "sensors_data": ["Sensors Analytics"],
    "alipay_sdk": ["Alipay"],
    "wechat_open_sdk": ["WeChat", "Tencent Weixin"],
    "baidu_location": ["Baidu Location"],
    "gaode_amap_location": ["AutoNavi / Amap"],
    "digital_turbine_fyber": ["Fyber"],
    "bytedance_applog": ["ByteDance AppLog", "Bytedance AppLog"],
    "heap": ["Heap"],
    "google_ump": [],
    "google_ads_identifier": [],
}
# Checked 2026-12-23 in the tracker list dated 2026-11-06: its signatures for these SDKs name
# older packages (com.yandex.metrica, com.vungle.publisher and .warren, com.appboy,
# com.kochava.base) than the versions built here use.
EXODUS_OLD_PACKAGES = {"yandex_appmetrica", "liftoff_vungle", "braze", "kochava"}


# ---------------------------------------------------------------------- helpers
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    r = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - r) / d, (c + r) / d)


def fmt_p(k: int, n: int) -> str:
    if n == 0:
        return "n/a"
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {k / n:.3f} [{lo:.2f}, {hi:.2f}]"


def in_build_table() -> list[dict]:
    return tomllib.loads((HERE / "in_build.toml").read_text())["sdk"]


def _class_names(path: Path) -> list[str]:
    """Class file names in a JAR, or in an AAR's classes.jar and libs/*.jar."""
    names: list[str] = []
    with zipfile.ZipFile(path) as z:
        if path.suffix == ".jar":
            return [n for n in z.namelist() if n.endswith(".class")]
        for inner in z.namelist():
            if inner == "classes.jar" or (inner.startswith("libs/") and inner.endswith(".jar")):
                with zipfile.ZipFile(io.BytesIO(z.read(inner))) as j:
                    names += [n for n in j.namelist() if n.endswith(".class")]
    return names


@functools.cache
def _has_package(ga: str, version: str, package: str) -> bool:
    group, artifact = ga.split(":")
    folder = ROOT / "m2" / group.replace(".", "/") / artifact / version
    for ext in (".aar", ".jar"):
        path = folder / f"{artifact}-{version}{ext}"
        if path.exists():
            prefix = package.replace(".", "/") + "/"
            return any(n.startswith(prefix) for n in _class_names(path))
    raise BenchError(f"{ga}:{version} is not in {ROOT / 'm2'}; run `build.py fetch`")


def transitive_ids(truth: dict, table: list[dict]) -> tuple[set[str], set[str]]:
    """SDKs in the app that it did not declare: (all of them, those only there as a copy
    compiled into another SDK). Negative and decoy apps have none by construction."""
    if truth.get("kind") not in ("single", "multi"):
        return set(), set()
    whole, copied = set(), set()
    for row in table:
        version = truth["resolved"].get(row["artifact"])
        if version is None:
            continue
        if "package" not in row:
            whole.add(row["id"])
        elif _has_package(row["artifact"], version, row["package"]):
            copied.add(row["id"])
        else:
            raise BenchError(f"in_build.toml: no {row['package']} in {row['artifact']}:{version}")
    declared = {s["id"] for s in truth["sdks"]}
    return (whole | copied) - declared, copied - whole - declared


def load_truth() -> dict:
    return json.loads((ROOT / "truth.json").read_text())


def load_scan(name: str, folder: Path = RESULTS / "apps") -> dict | None:
    p = folder / f"{name}.json"
    if not p.exists():
        return None
    return json.loads(p.read_text())


# ---------------------------------------------------------------------- commands
def cmd_scan(jobs: int):
    # Always from scratch: it takes a minute, and an old result would be scored as a new one.
    shutil.rmtree(RESULTS / "apps", ignore_errors=True)
    RESULTS.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        SDKLENS
        + [
            "batch",
            str(APKS),
            "--out",
            str(RESULTS),
            "--jobs",
            str(jobs),
            *scan_args(),
        ],
        check=False,
    )
    if r.returncode:
        sys.exit(r.returncode)


def cmd_source(jobs: int):
    """Scan single-SDK APKs together with a gradle.lockfile listing the resolved closure."""
    truth = load_truth()
    out = RESULTS / "source"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    projects = ROOT / "projects"
    todo = []
    for name, t in sorted(truth.items()):
        if not in_source_test(t):
            continue
        proj = projects / name
        (proj / "app").mkdir(parents=True, exist_ok=True)
        lines = ["# synthetic lockfile for the sdklens benchmark"]
        lines += [f"{ga}:{v}=releaseRuntimeClasspath" for ga, v in sorted(t["resolved"].items())]
        lines.append("empty=")
        (proj / "app" / "gradle.lockfile").write_text("\n".join(lines) + "\n")
        dest = out / f"{name}.json"
        todo.append((name, proj, dest))
    from concurrent.futures import ThreadPoolExecutor

    def run(item):
        name, proj, dest = item
        r = subprocess.run(
            SDKLENS
            + [
                "scan",
                *scan_args(),
                "--source",
                str(proj),
                str(APKS / f"{name}.apk"),
                "-o",
                str(dest),
            ],
            capture_output=True,
            text=True,
        )
        return name, r.returncode, r.stderr[-500:]

    failed = 0
    with ThreadPoolExecutor(jobs) as ex:
        for name, rc, err in ex.map(run, todo):
            failed += rc != 0
            print(("ok  " if rc == 0 else "FAIL") + f" {name} {'' if rc == 0 else err}", flush=True)

    if failed:
        sys.exit(f"{failed} scans failed")


def dex_classes(apk: Path) -> list[str]:
    """Class names defined in the APK's DEX files, dotted (com.foo.Bar)."""
    out = []
    with zipfile.ZipFile(apk) as z:
        for n in z.namelist():
            if not re.fullmatch(r"classes\d*\.dex", n):
                continue
            d = z.read(n)
            (string_ids_off,) = struct.unpack_from("<I", d, 0x3C)
            (type_ids_off,) = struct.unpack_from("<I", d, 0x44)
            class_defs_size, class_defs_off = struct.unpack_from("<II", d, 0x60)

            def string(i, d=d, string_ids_off=string_ids_off):
                (off,) = struct.unpack_from("<I", d, string_ids_off + 4 * i)
                while d[off] & 0x80:  # skip uleb128 length
                    off += 1
                off += 1
                end = d.index(b"\0", off)
                return d[off:end].decode("utf-8", "replace")

            for c in range(class_defs_size):
                (type_idx,) = struct.unpack_from("<I", d, class_defs_off + 32 * c)
                (desc_idx,) = struct.unpack_from("<I", d, type_ids_off + 4 * type_idx)
                s = string(desc_idx)
                if s.startswith("L") and s.endswith(";"):
                    out.append(s[1:-1].replace("/", "."))
    return out


def cmd_exodus():
    trackers_path = ROOT / "exodus" / "trackers.json"
    raw = trackers_path.read_bytes()
    data = json.loads(raw)
    trackers = (
        data["trackers"].values() if isinstance(data.get("trackers"), dict) else data["trackers"]
    )
    compiled = []
    for t in trackers:
        sig = t.get("code_signature") or ""
        if not sig.strip():
            continue
        try:
            compiled.append((t["name"], re.compile(sig)))
        except re.error:
            continue
    truth = load_truth()
    res = {}
    for name in sorted(truth):
        classes = dex_classes(APKS / f"{name}.apk")
        text = "\n".join(classes)  # "." never matches a newline, so this equals a per-class search
        found = sorted({tn for tn, rx in compiled if rx.search(text)})
        res[name] = found
    (RESULTS / "exodus.json").write_text(json.dumps(res, indent=1))
    known = {"trackers_sha256": sha256(raw), "names": sorted(n for n, _ in compiled)}
    (RESULTS / "exodus_names.json").write_text(json.dumps(known))
    print(f"exodus: {len(res)} apks, {len(compiled)} signatures")


# ---------------------------------------------------------------------- report
def findings_of(doc: dict) -> dict[str, dict]:
    return {f["sdk_id"]: f for f in doc.get("findings", [])}


def in_source_test(t: dict) -> bool:
    return t.get("kind") == "single" and t["variant"] != "r8agg"


def check_complete(what: str, expected, got) -> None:
    """BenchError unless both hold the same apps: a dropped app would change every rate."""
    missing, extra = sorted(set(expected) - set(got)), sorted(set(got) - set(expected))
    if missing or extra:
        raise BenchError(
            f"{what}: {len(missing)} apps missing {missing[:5]}, "
            f"{len(extra)} unexpected {extra[:5]}"
        )


def check_same_scanner(docs: dict[str, dict], registry_hash: str | None) -> str:
    """The sdklens version all scans share; BenchError when they, or the registry, differ."""
    seen = {(d["run"]["sdklens_version"], d["run"]["registry_content_hash"]) for d in docs.values()}
    if len(seen) != 1:
        raise BenchError(f"scans come from {len(seen)} different sdklens or registry versions")
    version, content_hash = seen.pop()
    if content_hash != registry_hash:
        raise BenchError("scans were made with another registry than the installed one; scan again")
    return version


def cmd_report():
    truth = load_truth()
    check_complete("build", [j["name"] for j in build.plan(build.load_config())], truth)
    scans = {name: doc for name in truth if (doc := load_scan(name)) is not None}
    check_complete("scan", truth, scans)
    src_dir = RESULTS / "source"
    sources = {p.stem: json.loads(p.read_text()) for p in src_dir.glob("*.json")}
    if src_dir.exists():
        check_complete("source", [n for n, t in truth.items() if in_source_test(t)], sources)
    registry = load(REGISTRY_ROOT)
    version = check_same_scanner(
        scans | {f"source/{n}": d for n, d in sources.items()}, registry.content_hash
    )
    table_rows = in_build_table()
    copied_found = 0
    rows = []  # one per (apk, sdk) pair, declared or found
    for name, t in sorted(truth.items()):
        doc = scans[name]
        found = findings_of(doc)
        declared = {s["id"]: s for s in t["sdks"]}
        trans, copied = transitive_ids(t, table_rows)
        copied_found += len(copied & set(found))
        renamed = doc.get("stats", {}).get("renamed_classes", 0)
        classes = doc.get("stats", {}).get("classes", 0) or 1
        base = {
            "apk": name,
            "variant": t["variant"],
            "kind": t.get("kind"),
            "renamed_pct": round(100 * renamed / classes, 1),
        }
        for sid, s in declared.items():
            f = found.get(sid)
            rows.append(
                {
                    **base,
                    "sdk": sid,
                    "truth": "declared",
                    "found": f is not None,
                    "init": (s.get("init") or "").split(":")[0],
                    "confidence": f and f["confidence"],
                    "kinds": sorted({e["kind"] for e in f["evidence"]}) if f else [],
                    "version_true": s["version"],
                    "version_found": f and f["version"],
                }
            )
        for sid in sorted(trans):
            f = found.get(sid)
            rows.append(
                {
                    **base,
                    "sdk": sid,
                    "truth": "transitive",
                    "found": f is not None,
                    "confidence": f and f["confidence"],
                    "kinds": sorted({e["kind"] for e in f["evidence"]}) if f else [],
                }
            )
        for sid, f in found.items():
            if sid in declared or sid in trans:
                continue
            rows.append(
                {
                    **base,
                    "sdk": sid,
                    "truth": "absent",
                    "found": True,
                    "confidence": f["confidence"],
                    "kinds": sorted({e["kind"] for e in f["evidence"]}),
                    "evidence": [(e["kind"], e["value"], e.get("detail")) for e in f["evidence"]][
                        :6
                    ],
                }
            )

    summary: dict = {
        "apks": len(truth),
        "scanned": len(scans),
        "sdklens": version,
        "registry": registry.version,
        "registry_content_hash": registry.content_hash,
    }
    md: list[str] = [
        f"sdklens {version}, registry {registry.version} ({registry.content_hash}); "
        f"{len(truth)} apps built, {len(scans)} scanned.\n"
    ]

    def table(header, body):
        md.append("| " + " | ".join(header) + " |")
        md.append("|" + "---|" * len(header))
        for r in body:
            md.append("| " + " | ".join(str(x) for x in r) + " |")
        md.append("")

    # overall by variant and kind
    md.append("### Overall (declared SDKs)\n")
    body = []
    for kind in ("single", "multi", "all"):
        for variant in ("plain", "r8", "r8agg", "all"):
            sel = [
                r
                for r in rows
                if (kind == "all" or r["kind"] == kind)
                and (variant == "all" or r["variant"] == variant)
                and r["kind"] in ("single", "multi")
            ]
            if not sel:
                continue
            tp = sum(1 for r in sel if r["truth"] == "declared" and r["found"])
            fn = sum(1 for r in sel if r["truth"] == "declared" and not r["found"])
            fp = sum(1 for r in sel if r["truth"] == "absent")
            apks = len({r["apk"] for r in sel})
            body.append([kind, variant, apks, tp, fn, fp, fmt_p(tp, tp + fp), fmt_p(tp, tp + fn)])
            summary[f"overall/{kind}/{variant}"] = {"tp": tp, "fn": fn, "fp": fp}
    table(
        ["apps", "variant", "APKs", "TP", "FN", "FP", "precision [95% CI]", "recall [95% CI]"], body
    )

    # recall at --min-confidence medium (what a user filtering LOW sees)
    md.append("### Recall when LOW findings are hidden (`--min-confidence medium`)\n")
    body = []
    for variant in ("plain", "r8", "r8agg"):
        sel = [
            r
            for r in rows
            if r["truth"] == "declared"
            and r["variant"] == variant
            and r["kind"] in ("single", "multi")
        ]
        k = sum(1 for r in sel if r["found"] and r["confidence"] in ("high", "medium"))
        body.append([variant, fmt_p(k, len(sel))])
    table(["variant", "recall at MEDIUM+"], body)

    # by confidence level: precision over all findings in SDK apps
    md.append("### Precision by reported confidence level (all findings in SDK apps)\n")
    body = []
    for lvl in LEVELS:
        sel = [r for r in rows if r["found"] and r["confidence"] == lvl]
        ok = sum(1 for r in sel if r["truth"] in ("declared", "transitive"))
        by_var = Counter(r["variant"] for r in sel)
        body.append(
            [
                lvl.upper(),
                len(sel),
                fmt_p(ok, len(sel)),
                ", ".join(f"{v} {c}" for v, c in sorted(by_var.items())),
            ]
        )
        summary[f"level/{lvl}"] = {"n": len(sel), "correct": ok}
    table(["level", "findings", "precision [95% CI]", "by variant"], body)

    md.append(
        f"{copied_found} of these findings name an SDK that is only there as a copy inside "
        "another SDK (in_build.toml, rows with `package`).\n"
    )
    summary["found_only_as_copy"] = copied_found

    md.append("### Recall after R8, by SDK and by renamed classes\n")
    shrunk = [r for r in rows if r["truth"] == "declared" and r["variant"] != "plain"]
    by_sdk = defaultdict(list)
    for r in shrunk:
        by_sdk[r["sdk"]].append(r["found"])
    body = [
        ["SDKs found in at least one R8 app", fmt_p(sum(map(any, by_sdk.values())), len(by_sdk))],
        ["SDKs found in every R8 app", fmt_p(sum(map(all, by_sdk.values())), len(by_sdk))],
    ]
    for lo, hi in ((0, 50), (50, 80), (80, 90), (90, 101)):
        sel = [r["found"] for r in shrunk if lo <= r["renamed_pct"] < hi]
        label = f"{lo}% to under {hi}%" if hi <= 100 else f"{lo}% or more"
        body.append([f"declared SDKs, {label} of classes renamed", f"{sum(sel)}/{len(sel)}"])
    table(["after R8", "found"], body)

    # transitive SDKs
    md.append("### SDKs pulled in transitively (in the build, not declared)\n")
    body = []
    tr = [r for r in rows if r["truth"] == "transitive"]
    for sid in sorted({r["sdk"] for r in tr}):
        for variant in ("plain", "r8", "r8agg"):
            sel = [r for r in tr if r["sdk"] == sid and r["variant"] == variant]
            if sel:
                body.append([sid, variant, f"{sum(r['found'] for r in sel)}/{len(sel)}"])
    table(["SDK", "variant", "found / in build"], body)

    # per SDK
    md.append("### Per SDK (single-SDK and multi-SDK apps; found / built)\n")
    body = []
    per_sdk = {}
    for sid in sorted({r["sdk"] for r in rows if r["truth"] == "declared"}):
        cells = [sid]
        sel_all = [r for r in rows if r["sdk"] == sid and r["truth"] == "declared"]
        init = Counter(r["init"] for r in sel_all if r["kind"] == "single").most_common(1)
        for variant in ("plain", "r8", "r8agg"):
            sel = [r for r in sel_all if r["variant"] == variant]
            k = sum(r["found"] for r in sel)
            conf = Counter(r["confidence"] for r in sel if r["found"])
            cells.append(
                f"{k}/{len(sel)}"
                + (
                    f" ({'/'.join(f'{c[0].upper()}{n}' for c, n in sorted(conf.items()))})"
                    if conf
                    else ""
                )
            )
        r8 = [r for r in sel_all if r["variant"] != "plain" and r["found"]]
        kinds = Counter(k for r in r8 for k in r["kinds"])
        cells.append(", ".join(sorted(kinds)) or "-")
        vt = [r for r in sel_all if r["found"]]
        exact = sum(1 for r in vt if r["version_found"] == r["version_true"])
        none = sum(1 for r in vt if not r["version_found"])
        cells.append(f"{exact}/{len(vt)}" + (f", {none} none" if none else ""))
        cells.append(init[0][0] if init else "")
        body.append(cells)
        per_sdk[sid] = cells
    summary["per_sdk"] = per_sdk
    table(
        [
            "SDK",
            "plain",
            "R8",
            "R8 aggressive",
            "evidence kinds left after R8",
            "version exact",
            "init",
        ],
        body,
    )

    # version accuracy
    md.append("### Version detection (declared SDKs that were found)\n")
    vt = [r for r in rows if r["truth"] == "declared" and r["found"]]
    exact = [r for r in vt if r["version_found"] == r["version_true"]]
    none = [r for r in vt if not r["version_found"]]
    wrong = [r for r in vt if r["version_found"] and r["version_found"] != r["version_true"]]
    body = [
        ["exact", fmt_p(len(exact), len(vt))],
        ["none reported", f"{len(none)}"],
        ["different", f"{len(wrong)}"],
    ]
    table(["outcome", "count"], body)
    if wrong:
        md.append("Different versions:\n")
        table(
            ["SDK", "built", "reported", "APK"],
            sorted(
                {
                    (r["sdk"], r["version_true"], r["version_found"], r["apk"].rsplit("-", 1)[0])
                    for r in wrong
                }
            ),
        )
    summary["version"] = {
        "found": len(vt),
        "exact": len(exact),
        "none": len(none),
        "wrong": len(wrong),
    }

    # false positives
    md.append("### Findings for SDKs not in the build (false positives)\n")
    fps = [r for r in rows if r["truth"] == "absent"]
    table(
        ["APK", "SDK", "confidence", "evidence"],
        [
            [
                r["apk"],
                r["sdk"],
                r["confidence"],
                "; ".join(f"{k} {v}" for k, v, _ in r.get("evidence", [])),
            ]
            for r in fps
        ],
    )
    summary["false_positives"] = [{k: r[k] for k in ("apk", "sdk", "confidence")} for r in fps]

    # misses
    md.append("### Missed declared SDKs\n")
    fns = [r for r in rows if r["truth"] == "declared" and not r["found"]]
    table(
        ["APK", "SDK", "init", "renamed %"],
        [[r["apk"], r["sdk"], r["init"], r["renamed_pct"]] for r in fns],
    )
    summary["misses"] = [{k: r[k] for k in ("apk", "sdk", "init", "variant")} for r in fns]

    # negatives and decoys
    md.append("### Negative and decoy apps\n")
    body = []
    for name, t in sorted(truth.items()):
        if t.get("kind") not in ("negative", "decoy"):
            continue
        doc = scans[name]
        fs = [f"{f['sdk_id']} ({f['confidence']})" for f in doc["findings"]]
        decl = [s["id"] for s in t["sdks"]]
        body.append(
            [
                name,
                ", ".join(t["negatives"]) or "-",
                ", ".join(decl) or "-",
                len(t.get("decoys", [])),
                ", ".join(fs) or "none",
            ]
        )
    table(["APK", "libraries", "declared SDKs", "decoy packages", "findings"], body)

    # source comparison
    if sources:
        md.append("### Binary + synthetic gradle.lockfile (single-SDK apps)\n")
        body = []
        stats = defaultdict(Counter)
        for name, t in sorted(truth.items()):
            if name not in sources:
                continue
            doc = sources[name]
            found = findings_of(doc)
            for s in t["sdks"]:
                f = found.get(s["id"])
                only_src = {
                    x["sdk_id"]
                    for x in (doc.get("comparison") or {}).get("sdks", [])
                    if x["presence"] == "only_in_source"
                }
                if f:
                    key = f["confidence"]
                else:
                    key = "only in source" if s["id"] in only_src else "missed"
                stats[t["variant"]][key] += 1
        for variant, c in sorted(stats.items()):
            n = sum(c.values())
            levels = ("high", "medium", "low", "only in source", "missed")
            body.append([variant, n] + [c.get(level, 0) for level in levels])
        table(
            [
                "variant",
                "declared SDKs",
                "HIGH",
                "MEDIUM",
                "LOW",
                "only in source (not seen in the APK)",
                "missed",
            ],
            body,
        )
        summary["source"] = {v: dict(c) for v, c in stats.items()}

    # exodus
    ex_path = RESULTS / "exodus.json"
    if ex_path.exists():
        ex = json.loads(ex_path.read_text())
        known = json.loads((RESULTS / "exodus_names.json").read_text())
        exodus_known = set(known["names"])
        check_complete("exodus", truth, ex)
        summary["exodus_trackers_sha256"] = known["trackers_sha256"]
        md.append("### Exodus-style class-signature detection on the same APKs\n")
        body = []
        unmapped = set()
        old_names = ", ".join(sorted(EXODUS_OLD_PACKAGES))
        for label, skip in (("all", set()), ("without old signatures", EXODUS_OLD_PACKAGES)):
            for variant in ("plain", "r8", "r8agg"):
                k_s = k_e = n = 0
                for name, t in truth.items():
                    if t["variant"] != variant or t.get("kind") not in ("single", "multi"):
                        continue
                    found = findings_of(scans[name])
                    for s in t["sdks"]:
                        names = [x for x in EXODUS_NAMES.get(s["id"], []) if x in exodus_known]
                        if not names:
                            unmapped.add(s["id"])
                        if not names or s["id"] in skip:
                            continue
                        n += 1
                        k_s += s["id"] in found
                        k_e += any(x in ex[name] for x in names)
                body.append([label, variant, n, fmt_p(k_s, n), fmt_p(k_e, n)])
                summary[f"exodus/{label}/{variant}"] = {"n": n, "sdklens": k_s, "exodus": k_e}
        table(
            [
                "SDKs",
                "variant",
                "declared SDKs with an Exodus tracker",
                "sdklens recall",
                "Exodus-style recall",
            ],
            body,
        )
        md.append(
            f"Old signatures: the Exodus list names older packages for {old_names} than the "
            f"versions built here use. Not compared, no tracker in the list: "
            f"{', '.join(sorted(unmapped))}.\n"
        )
        # trackers Exodus names in single-SDK apps beyond the SDKs in the build
        extra = Counter()
        for name, t in truth.items():
            if t.get("kind") != "single":
                continue
            ok_ids = {s["id"] for s in t["sdks"]} | transitive_ids(t, table_rows)[0]
            ok_names = {x for i in ok_ids for x in EXODUS_NAMES.get(i, [])}
            for tracker in ex[name]:
                if tracker not in ok_names:
                    extra[(t["sdks"][0]["id"], tracker)] += 1
        if extra:
            md.append(
                "Exodus-style trackers named in single-SDK apps that are not the SDK in the build "
                "(APKs, all variants):\n"
            )
            table(
                ["SDK built", "Exodus tracker reported", "APKs"],
                [[a, b, n] for (a, b), n in sorted(extra.items())],
            )
        summary["exodus_extra"] = {f"{a}|{b}": n for (a, b), n in extra.items()}
        neg = {
            name: ex[name]
            for name, t in truth.items()
            if t.get("kind") in ("negative", "decoy") and name in ex
        }
        md.append(
            "Exodus-style hits on negative/decoy apps: "
            + (", ".join(f"{k}: {', '.join(v)}" for k, v in sorted(neg.items()) if v) or "none")
            + "\n"
        )
        summary["exodus_negative_hits"] = neg

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "rows.json").write_text(json.dumps(rows, indent=1))
    (RESULTS / "summary.json").write_text(json.dumps(summary, indent=1))
    (RESULTS / "tables.md").write_text("\n".join(md))
    print("\n".join(md))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["scan", "source", "exodus", "report"])
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    commands = {
        "scan": lambda: cmd_scan(a.jobs),
        "source": lambda: cmd_source(a.jobs),
        "exodus": cmd_exodus,
        "report": cmd_report,
    }
    try:
        commands[a.cmd]()
    except BenchError as e:
        sys.exit(f"error: {e}")


if __name__ == "__main__":
    main()
