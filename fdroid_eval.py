"""False-positive control on a local corpus of 31 F-Droid apps, which is not published.

For each app, the expected registry SDKs are those whose `lockfile_names` match a declared
dependency that ships (scope runtime or transitive, not removed by the F-Droid recipe, maven /
pub / npm). Findings outside that set are listed for manual review; declared SDKs that were not
found are listed as misses. Gradle transitive dependencies are not in the corpus truth, so a
finding may be correct and still unexpected; each is checked by hand
(sdklens docs/accuracy-details.md).

  python fdroid_eval.py [CORPUS]     # default ~/sdklens-corpus
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from common import REGISTRY_ROOT, ROOT, scan_args

REGISTRY = REGISTRY_ROOT / "sdks"


def names_to_ids() -> dict[str, str]:
    out = {}
    for f in REGISTRY.glob("*.toml"):
        d = tomllib.loads(f.read_text())
        for n in d.get("signals", {}).get("lockfile_names", []):
            out[n] = d["id"]
    return out


def match(eco: str, name: str, table: dict[str, str]) -> str | None:
    key = {"maven": "maven", "pub": "pub", "npm": "npm"}.get(eco)
    if not key:
        return None
    if f"{key}:{name}" in table:
        return table[f"{key}:{name}"]
    if key == "maven":
        g = name.split(":")[0]
        return table.get(f"maven:{g}:*")
    return None


def locked(dep_dir: Path) -> set[str]:
    """Package names in the app's npm/pub lock files (adapted from the corpus's
    framework_eval.py)."""
    names: set[str] = set()
    for f in dep_dir.rglob("*"):
        if "node_modules" in f.parts or not f.is_file():
            continue
        if f.name == "package-lock.json":
            d = json.loads(f.read_text())
            for k in d.get("packages", {}):
                m = re.search(r"node_modules/((?:@[^/]+/)?[^/]+)$", k)
                if m:
                    names.add(m.group(1))

            def walk(deps):
                for k, v in (deps or {}).items():
                    names.add(k)
                    walk(v.get("dependencies"))

            walk(d.get("dependencies"))
        elif f.name == "yarn.lock":
            for line in f.read_text().splitlines():
                if (
                    line
                    and not line[0].isspace()
                    and not line.startswith("#")
                    and line.endswith(":")
                ):
                    for part in line[:-1].split(", "):
                        part = part.strip('"')
                        i = part.rfind("@")
                        if i > 0:
                            names.add(part[:i].removeprefix("npm:"))
        elif f.name == "pubspec.lock":
            for m in re.finditer(r"^  ([a-z0-9_]+):$", f.read_text(), re.M):
                names.add(m.group(1))
    return names


def row(*cells) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def framework_rows(corpus: Path, manifest: list, out: Path) -> None:
    print(
        "\n"
        + row(
            "app",
            "framework",
            "packages recovered (strong / weak)",
            "in declared or lock files: strong",
            "weak",
            "recall of declared runtime packages",
        )
    )
    print("|---|---|---|---|---|---|")
    tot = {"strong": [0, 0], "weak": [0, 0], "rt": [0, 0]}
    for app in manifest:
        if app["framework"] == "native":
            continue
        dest = out / f"{app['package']}.json"
        if not dest.exists():
            continue
        doc = json.loads(dest.read_text())
        eco = ("npm", "pub")
        decl_all = {d["name"] for d in app["declared_dependencies"] if d["ecosystem"] in eco}
        decl_rt = {
            d["name"]
            for d in app["declared_dependencies"]
            if d["ecosystem"] in eco and d["scope"] == "runtime"
        }
        known = decl_all | locked(corpus / "deps" / app["package"])
        strong, weak = set(), set()
        for fw in doc.get("frameworks", []):
            for p in fw["packages"]:
                if p["role"] != "dependency":
                    continue
                (strong if p["strength"] == "strong" else weak).add(p["name"])
        allr = strong | weak
        ks, kw, kr = len(strong & known), len(weak & known), len(allr & decl_rt)
        tot["strong"][0] += ks
        tot["strong"][1] += len(strong)
        tot["weak"][0] += kw
        tot["weak"][1] += len(weak)
        tot["rt"][0] += kr
        tot["rt"][1] += len(decl_rt)
        print(
            row(
                app["package"],
                app["framework"],
                f"{len(strong)} / {len(weak)}",
                f"{ks}/{len(strong)}",
                f"{kw}/{len(weak)}",
                f"{kr}/{len(decl_rt)}",
            )
        )
    print(
        row(
            "**total**",
            "",
            f"{tot['strong'][1]} / {tot['weak'][1]}",
            f"{tot['strong'][0]}/{tot['strong'][1]}",
            f"{tot['weak'][0]}/{tot['weak'][1]}",
            f"{tot['rt'][0]}/{tot['rt'][1]}",
        )
    )
    print()


def main():
    corpus = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "sdklens-corpus"
    if not (corpus / "manifest.json").exists():
        sys.exit(f"no corpus at {corpus}: this test needs a local corpus that is not published")
    out = ROOT / "results" / "fdroid"
    shutil.rmtree(out, ignore_errors=True)  # never score old scans
    out.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((corpus / "manifest.json").read_text())
    table = names_to_ids()
    rows, tp, fn, unexpected = [], 0, 0, 0
    levels: dict[str, int] = {}
    errors = 0
    for app in manifest:
        dest = out / f"{app['package']}.json"
        if not dest.exists():
            r = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "sdklens",
                    "scan",
                    *scan_args(),
                    str(corpus / app["apk_path"]),
                    "-o",
                    str(dest),
                ],
                capture_output=True,
                text=True,
            )
            if r.returncode != 0:
                errors += 1
                rows.append(
                    (app["package"], app["framework"], "SCAN ERROR", r.stderr[-200:], "", "", "")
                )
                continue
        doc = json.loads(dest.read_text())
        found = {f["sdk_id"]: f for f in doc["findings"]}
        expected, other_flavour = set(), set()
        for d in app["declared_dependencies"]:
            sid = match(d.get("ecosystem", ""), d.get("name", ""), table)
            if not sid:
                continue
            if d.get("scope") in ("runtime", "transitive") and not d.get("removed_by_fdroid"):
                expected.add(sid)
            else:
                other_flavour.add(sid)
        for f in found.values():
            levels[f["confidence"]] = levels.get(f["confidence"], 0) + 1
        hit = expected & set(found)
        miss = expected - set(found)
        extra = set(found) - expected
        tp += len(hit)
        fn += len(miss)
        unexpected += len(extra)
        renamed = doc["stats"].get("renamed_classes", 0) / max(doc["stats"].get("classes", 0), 1)
        rows.append(
            (
                app["package"],
                app["framework"],
                ", ".join(f"{s} ({found[s]['confidence']})" for s in sorted(hit)) or "-",
                ", ".join(sorted(miss)) or "-",
                ", ".join(f"{s} ({found[s]['confidence']})" for s in sorted(extra)) or "-",
                ", ".join(sorted(other_flavour - set(found))) or "-",
                f"{100 * renamed:.0f}%",
            )
        )
    print(
        row(
            "app",
            "framework",
            "found and declared",
            "declared, not found",
            "found, not declared",
            "declared but not shipped (correctly absent)",
            "renamed classes",
        )
    )
    print("|---|---|---|---|---|---|---|")
    for r in rows:
        print("| " + " | ".join(r) + " |")
    framework_rows(corpus, manifest, out)
    print(
        f"\napps scanned {len(manifest) - errors} of {len(manifest)}; declared+found {tp}; "
        f"declared not found {fn}; "
        f"found not declared {unexpected}; levels {levels}"
    )
    if errors:
        sys.exit(f"{errors} scans failed: the totals above are not complete")


if __name__ == "__main__":
    main()
