"""A minimal Android manifest merger for the benchmark (not AGP's merger).

Takes the app's own manifest skeleton and every library manifest, and copies into the app:
permissions, features, `<queries>` entries and the children of `<application>` (activities,
services, receivers, providers, meta-data, ...). First definition wins, keyed by
(tag, android:name). Placeholders: `${applicationId}` becomes the app package; any other
`${...}` becomes "bench". Relative class names (".Foo") are resolved against the library's
package. `tools:*` attributes are dropped and `tools:node="remove"` elements skipped.

Library resources are not compiled, so attributes that point at library resources
(`@string/...`, `@xml/...`, `?attr/...`) are dropped; `@android:` references stay.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

A = "http://schemas.android.com/apk/res/android"
T = "http://schemas.android.com/tools"
ET.register_namespace("android", A)
ET.register_namespace("tools", T)
NAME = f"{{{A}}}name"
COMPONENTS = {"activity", "activity-alias", "service", "receiver", "provider"}
TOP_LEVEL = {
    "uses-permission",
    "uses-permission-sdk-23",
    "permission",
    "permission-group",
    "permission-tree",
    "uses-feature",
    "supports-screens",
    "uses-configuration",
}


def _clean(el: ET.Element, app_pkg: str, lib_pkg: str) -> ET.Element | None:
    if el.get(f"{{{T}}}node") in ("remove", "removeAll"):
        return None
    out = ET.Element(el.tag)
    for k, v in el.attrib.items():
        if k.startswith(f"{{{T}}}"):
            continue
        v = v.replace("${applicationId}", app_pkg)
        v = re.sub(r"\$\{[^}]*\}", "bench", v)
        if (
            v.startswith("@") and not v.startswith(("@android:", "@null", "@*android:"))
        ) or v.startswith("?"):
            continue
        if k in (NAME, f"{{{A}}}targetActivity") and el.tag in COMPONENTS and lib_pkg:
            if v.startswith("."):
                v = lib_pkg + v
            elif "." not in v:
                v = f"{lib_pkg}.{v}"
        out.set(k, v)
    for child in el:
        c = _clean(child, app_pkg, lib_pkg)
        if c is not None:
            out.append(c)
    return out


def _merge_children(into: ET.Element, other: ET.Element) -> None:
    have = {(ch.tag, ch.get(NAME), ET.tostring(ch, encoding="unicode")) for ch in into}
    names = {(ch.tag, ch.get(NAME)) for ch in into if ch.get(NAME)}
    for ch in other:
        k = (ch.tag, ch.get(NAME), ET.tostring(ch, encoding="unicode"))
        if k in have or (ch.get(NAME) and (ch.tag, ch.get(NAME)) in names):
            continue
        into.append(ch)


def merge_manifests(
    app_pkg: str,
    libs: list[tuple[str, Path]],
    out: Path,
    min_sdk: int,
    activity: str = ".MainActivity",
) -> None:
    root = ET.Element("manifest", {"package": app_pkg})
    ET.SubElement(
        root, "uses-sdk", {f"{{{A}}}minSdkVersion": str(min_sdk), f"{{{A}}}targetSdkVersion": "35"}
    )
    app = ET.Element("application", {f"{{{A}}}label": "bench", f"{{{A}}}allowBackup": "false"})
    main = ET.SubElement(app, "activity", {NAME: app_pkg + activity, f"{{{A}}}exported": "true"})
    f = ET.SubElement(main, "intent-filter")
    ET.SubElement(f, "action", {NAME: "android.intent.action.MAIN"})
    ET.SubElement(f, "category", {NAME: "android.intent.category.LAUNCHER"})
    queries = ET.Element("queries")
    seen: set[tuple[str, str]] = {("activity", app_pkg + activity)}
    top: list[ET.Element] = []
    query_seen: set[str] = set()
    by_key: dict[tuple[str, str], ET.Element] = {}
    for _ga, path in libs:
        try:
            lroot = ET.parse(path).getroot()
        except ET.ParseError:
            continue
        lib_pkg = lroot.get("package", "")
        for el in lroot:
            if el.tag in TOP_LEVEL:
                c = _clean(el, app_pkg, lib_pkg)
                if c is None:
                    continue
                key = (c.tag, c.get(NAME, ET.tostring(c, encoding="unicode")))
                if key not in seen:
                    seen.add(key)
                    top.append(c)
            elif el.tag == "queries":
                for q in el:
                    c = _clean(q, app_pkg, lib_pkg)
                    if c is None:
                        continue
                    s = ET.tostring(c, encoding="unicode")
                    if s not in query_seen:
                        query_seen.add(s)
                        queries.append(c)
            elif el.tag == "application":
                for child in el:
                    c = _clean(child, app_pkg, lib_pkg)
                    if c is None:
                        continue
                    key = (c.tag, c.get(NAME, ET.tostring(c, encoding="unicode")))
                    if key in seen:
                        # same component from several libraries (Firebase's
                        # ComponentDiscoveryService): merge their children, as AGP does
                        if key in by_key:
                            _merge_children(by_key[key], c)
                        continue
                    seen.add(key)
                    by_key[key] = c
                    app.append(c)
    for c in top:
        root.append(c)
    if len(queries):
        root.append(queries)
    root.append(app)
    ET.indent(root)
    out.write_bytes(ET.tostring(root, xml_declaration=True, encoding="utf-8"))
