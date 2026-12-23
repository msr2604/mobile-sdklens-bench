"""Build synthetic test APKs that contain known SDKs, without Gradle.

Steps for one APK:
1. resolve the SDK coordinates and their runtime dependencies (resolve.py), highest
   version wins across SDKs, as in Gradle;
2. write a tiny app: a MainActivity that calls each SDK's `init` snippet (sdks.toml);
   compile it with javac against android.jar and the SDK jars;
3. merge the AAR manifests into the app manifest (manifest.py), link it with aapt2;
4. dex the app and library classes: D8 (no shrinking) or R8 (`--release`, full mode) with the
   libraries' consumer rules, aapt2's manifest keep rules and proguard-defaults.pro;
5. add native libraries (arm64-v8a), assets and Java resources (META-INF/*.version and the
   like), zipalign and sign with a throwaway debug key.

Library Android resources (res/) are NOT compiled; manifest attributes that point to library
resources are dropped. See README.md, "Limits".

Usage:
  python build.py fetch                 # download R8 and every SDK in sdks.toml
  python build.py lock                  # pin new versions: rewrite artifacts.lock.json
  python build.py build [--only ID ...] [--jobs N]
The output goes to $SDKLENS_BENCH (default ~/sdklens-bench): apks/*.apk and truth.json.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tomllib
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from common import HERE, REGISTRY_ROOT, ROOT, BenchError, pinned
from manifest import merge_manifests
from resolve import Lock, Resolver
from rules import write_rules

M2 = ROOT / "m2"
EXTRACT = ROOT / "extract"
APKS = ROOT / "apks"
_DEFAULT_SDK = "Library/Android/sdk" if sys.platform == "darwin" else "Android/Sdk"
SDK_HOME = Path(os.environ.get("ANDROID_HOME", Path.home() / _DEFAULT_SDK))
BUILD_TOOLS = SDK_HOME / "build-tools" / "36.0.0"
ANDROID_JAR = SDK_HOME / "platforms" / "android-35" / "android.jar"
R8_VERSION = "9.5.34"
R8_JAR = ROOT / "tools" / f"r8-{R8_VERSION}.jar"
R8_URL = (
    f"https://dl.google.com/dl/android/maven2/com/android/tools/r8/{R8_VERSION}/r8-{R8_VERSION}.jar"
)
R8_SHA256 = "4707833a0187bc2715a0f7da0193954a27e411bfdf2f4ebdd320d35fdb630a35"
KEYSTORE = ROOT / "tools" / "debug.keystore"
REGISTRY = REGISTRY_ROOT / "sdks"
LOCK_FILE = HERE / "artifacts.lock.json"
SEED = 2026
R8AGG_SUBSET = 18
MIN_API = 24
JAVA_MEM = os.environ.get("BENCH_JAVA_MEM", "3g")
THREADS = os.environ.get("BENCH_THREADS", "3")
ABI = "arm64-v8a"

# app code that only *looks* like an SDK: own package, and packages that share a string
# prefix (not a package-segment prefix) with registry packages.
DECOY_PACKAGES = [
    "io.sentryx.client",
    "com.applovinx.core",
    "com.adjust.sdkx.util",
    "com.my.targeting.engine",
    "com.qq.ex.widget",
    "com.umengx.helper",
    "com.flurryx.metrics",
    "com.igexinx.push",
    "com.mixpanelx.events",
    "com.appsflyerx.tools",
    "com.bugsnagger.log",
    "com.onesignalx.notify",
]


def load_config() -> dict:
    return tomllib.loads((HERE / "sdks.toml").read_text())


def registry_prefixes() -> dict[str, list[str]]:
    out = {}
    for f in REGISTRY.glob("*.toml"):
        d = tomllib.loads(f.read_text())
        out[d["id"]] = d.get("signals", {}).get("android_packages", [])
    return out


_LOCK: Lock | None = None


def lock() -> Lock:
    global _LOCK
    if _LOCK is None:
        _LOCK = Lock(LOCK_FILE)
    return _LOCK


def resolver_for(repos: list[str]) -> Resolver:
    """Google and Maven Central first, so a vendor's repository cannot answer for their files."""
    order = ["google", "central"]
    for r in repos:
        if r not in order:
            order.append(r)
    return Resolver(M2, order, log=lambda *a: None, lock=lock())


def split(coord: str) -> tuple[str, str, str]:
    g, a, v = coord.split(":")
    return g, a, v


# ---------------------------------------------------------------------- artifacts
_EXTRACT_LOCK = threading.Lock()


def extract(path: Path) -> Path:
    """Unpack an AAR once; a JAR is returned as is (its own folder holds nothing)."""
    if path.suffix != ".aar":
        return path
    with _EXTRACT_LOCK:
        return _extract(path)


def _extract(path: Path) -> Path:
    dest = EXTRACT / path.relative_to(M2).with_suffix("")
    if (dest / ".done").exists():
        return dest
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            n = info.filename
            if n.startswith("res/") or n.startswith("/") or ".." in n:
                continue
            if n.startswith("jni/") and f"/{ABI}/" not in n:
                # keep the first ABI only when the AAR has no arm64-v8a
                abis = {
                    x.split("/")[1]
                    for x in z.namelist()
                    if x.startswith("jni/") and x.count("/") >= 2
                }
                if ABI in abis or not abis or n.split("/")[1] != sorted(abis)[0]:
                    continue
            z.extract(info, dest)
    (dest / ".done").write_text("")
    return dest


class Library:
    def __init__(self, ga: str, version: str, path: Path):
        self.ga, self.version, self.path = ga, version, path
        self.dir = extract(path)
        self.is_aar = path.suffix == ".aar"

    @property
    def jars(self) -> list[Path]:
        if not self.is_aar:
            return [self.path]
        out = []
        if (self.dir / "classes.jar").exists():
            out.append(self.dir / "classes.jar")
        out += sorted((self.dir / "libs").glob("*.jar")) if (self.dir / "libs").exists() else []
        return out

    @property
    def manifest(self) -> Path | None:
        p = self.dir / "AndroidManifest.xml" if self.is_aar else None
        return p if p and p.exists() else None

    @property
    def consumer_rules(self) -> list[Path]:
        if not self.is_aar:
            return []
        p = self.dir / "proguard.txt"
        return [p] if p.exists() else []

    def native_libs(self) -> list[Path]:
        jni = self.dir / "jni" if self.is_aar else None
        return sorted(jni.rglob("*.so")) if jni and jni.exists() else []

    def assets(self) -> list[tuple[str, Path]]:
        a = self.dir / "assets" if self.is_aar else None
        if not a or not a.exists():
            return []
        return [
            (f"assets/{p.relative_to(a).as_posix()}", p)
            for p in sorted(a.rglob("*"))
            if p.is_file()
        ]


def fetch_closure(roots: list[dict], log=print) -> tuple[dict[str, str], list[Library]]:
    repos: list[str] = []
    for r in roots:
        if r.get("repo") and r["repo"] not in repos:
            repos.append(r["repo"])
    res = resolver_for(repos)
    chosen = res.resolve([split(r["coord"]) for r in roots])
    root_names = {":".join(split(r["coord"])[:2]) for r in roots}
    libs = []
    for ga, v in sorted(chosen.items()):
        g, a = ga.split(":")
        p = res.artifact(g, a, v)
        if p is None:
            if ga in root_names:
                raise BenchError(f"no AAR or JAR for {ga}:{v}")
            continue
        libs.append(Library(ga, v, p))
    return chosen, libs


# ---------------------------------------------------------------------- app code
INIT_TMPL = """package com.bench.init;
public final class Init_{name} {{
  public static void run(android.app.Activity a) {{
    try {{
      android.content.Context c = a;
      android.app.Application app = a.getApplication();
      {body}
    }} catch (Throwable t) {{ android.util.Log.d("bench", "{name}", t); }}
  }}
}}
"""

MAIN_TMPL = """package {pkg};
public class MainActivity extends android.app.Activity {{
  @Override protected void onCreate(android.os.Bundle b) {{
    super.onCreate(b);
{calls}
  }}
}}
"""

DECOY_TMPL = """package {pkg};
public final class {cls} {{
  private final String name;
  public {cls}(String name) {{ this.name = name; }}
  public String track(String event) {{ return name + ":" + event; }}
  public static {cls} create() {{ return new {cls}("decoy"); }}
}}
"""


def javac(src_dir: Path, out: Path, classpath: list[Path]) -> tuple[bool, str]:
    files = [str(p) for p in src_dir.rglob("*.java")]
    cp = os.pathsep.join([str(ANDROID_JAR)] + [str(p) for p in classpath])
    # Without a processor path, javac looks for compiler plugins in the library jars and runs
    # them, -proc:none or not. An empty folder there keeps downloaded code from running.
    out.mkdir(parents=True, exist_ok=True)
    no_plugins = out.with_name(out.name + "-no-plugins")
    no_plugins.mkdir(exist_ok=True)
    r = subprocess.run(
        [
            "javac",
            "-nowarn",
            "-proc:none",
            "-processorpath",
            str(no_plugins),
            "-source",
            "11",
            "-target",
            "11",
            "-encoding",
            "utf8",
            "-Xlint:-options",
            "-cp",
            cp,
            "-d",
            str(out),
            *files,
        ],
        capture_output=True,
        text=True,
    )
    return r.returncode == 0, r.stderr[-3000:]


def class_ref(sdk_id: str, prefixes: list[str], root_libs: list[Library]) -> str | None:
    """A public top-level class of the SDK, for apps whose init snippet did not compile."""
    best = None
    for lib in root_libs:
        for jar in lib.jars:
            with zipfile.ZipFile(jar) as z:
                for n in sorted(z.namelist()):
                    if not n.endswith(".class") or "$" in n or n.startswith("META-INF"):
                        continue
                    cls = n[:-6].replace("/", ".")
                    if not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", cls):
                        continue  # the name goes into Java source
                    if prefixes and not any(cls == p or cls.startswith(p + ".") for p in prefixes):
                        continue
                    data = z.read(n)
                    # access flags follow the constant pool; checking ACC_PUBLIC cheaply is
                    # awkward, so prefer names without "internal"/"impl" segments
                    score = (
                        ("internal" in cls) or ("impl" in cls.lower()),
                        cls.count("."),
                        len(cls),
                    )
                    if best is None or score < best[0]:
                        best = (score, cls)
                    del data
    return best[1] if best else None


def write_app(
    work: Path, pkg: str, sdks: list[dict], libs: list[Library], prefixes, decoys: list[str]
) -> dict[str, str]:
    """Write and compile the app; returns {sdk id: "snippet" | "class-ref:<cls>" | "none"}."""
    src = work / "src"
    classes = work / "classes"
    classes.mkdir(parents=True, exist_ok=True)
    cp = [j for lib in libs for j in lib.jars]
    modes: dict[str, str] = {}
    bodies: dict[str, str] = {}
    for s in sdks:
        name = re.sub(r"\W", "_", s["id"])
        d = work / "probe" / name
        (d / "com/bench/init").mkdir(parents=True, exist_ok=True)
        (d / "com/bench/init" / f"Init_{name}.java").write_text(
            INIT_TMPL.format(name=name, body=s.get("init", ""))
        )
        ok, err = javac(d, work / "probe_out" / name, cp) if s.get("init") else (False, "no init")
        if ok:
            modes[s["id"]], bodies[name] = "snippet", s["init"]
        else:
            root_ga = ":".join(split(s["coord"])[:2])
            root = [lib for lib in libs if lib.ga == root_ga]
            cls = class_ref(s["id"], prefixes.get(s["id"], []), root)
            if cls:
                modes[s["id"]] = f"class-ref:{cls}"
                bodies[name] = f'android.util.Log.d("bench", {cls}.class.getName());'
            else:
                modes[s["id"]] = "none"
                bodies[name] = ""
            (work / "init_errors.txt").open("a").write(f"== {s['id']}\n{err}\n")
    shutil.rmtree(work / "probe", ignore_errors=True)
    shutil.rmtree(work / "probe_out", ignore_errors=True)
    (src / "com/bench/init").mkdir(parents=True, exist_ok=True)
    calls = []
    for name, body in bodies.items():
        (src / "com/bench/init" / f"Init_{name}.java").write_text(
            INIT_TMPL.format(name=name, body=body)
        )
        calls.append(f"    com.bench.init.Init_{name}.run(this);")
    for i, dp in enumerate(decoys):
        cls = "Tracker" if i % 2 == 0 else "Analytics"
        p = src / dp.replace(".", "/")
        p.mkdir(parents=True, exist_ok=True)
        (p / f"{cls}.java").write_text(DECOY_TMPL.format(pkg=dp, cls=cls))
        calls.append(f'    android.util.Log.d("bench", {dp}.{cls}.create().track("open"));')
    mp = src / pkg.replace(".", "/")
    mp.mkdir(parents=True, exist_ok=True)
    (mp / "MainActivity.java").write_text(MAIN_TMPL.format(pkg=pkg, calls="\n".join(calls)))
    ok, err = javac(src, classes, cp)
    if not ok:
        raise RuntimeError(f"app does not compile:\n{err}")
    return modes


# ---------------------------------------------------------------------- dex + package
SKIP_RES = re.compile(
    r"^(META-INF/MANIFEST\.MF|META-INF/[^/]+\.(SF|RSA|DSA|EC)|META-INF/versions/.*|"
    r"META-INF/proguard/.*|META-INF/com\.android\.tools/.*|module-info\.class|.*/)$"
)


def program_jar(
    work: Path, libs: list[Library]
) -> tuple[Path, dict[str, bytes], list[tuple[str, str]]]:
    """One deduplicated jar of app + library classes (first definition wins), the Java
    resources to package, and the (source, text) of rules embedded in the jars."""
    out = work / "program.jar"
    seen: set[str] = set()
    resources: dict[str, bytes] = {}
    rules: list[tuple[str, str]] = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zo:
        for p in sorted((work / "classes").rglob("*.class")):
            n = p.relative_to(work / "classes").as_posix()
            seen.add(n)
            zo.write(p, n)
        for lib in libs:
            for jar in lib.jars:
                with zipfile.ZipFile(jar) as z:
                    names = z.namelist()
                    tools = [
                        n
                        for n in names
                        if n.startswith("META-INF/com.android.tools/")
                        and not n.endswith("/")
                        and re.match(r"META-INF/com\.android\.tools/r8(-from-[^/]+)?/", n)
                    ]
                    pg = [
                        n
                        for n in names
                        if n.startswith("META-INF/proguard/") and not n.endswith("/")
                    ]
                    for n in tools or pg:
                        rules.append((f"{lib.ga} {n}", z.read(n).decode("utf-8", "replace")))
                    for n in names:
                        if n.endswith(".class"):
                            if (
                                n in seen
                                or n.startswith("META-INF/")
                                or n.endswith("module-info.class")
                            ):
                                continue
                            seen.add(n)
                            zo.writestr(n, z.read(n))
                        elif not SKIP_RES.match(n) and n not in resources:
                            resources[n] = z.read(n)
    return out, resources, rules


DEFAULT_RULES = HERE / "proguard-defaults.pro"
AGGRESSIVE = "-repackageclasses ''\n-allowaccessmodification\n-overloadaggressively\n"


def dex(work: Path, prog: Path, variant: str, rule_files: list[Path]) -> Path:
    out = work / "dex"
    out.mkdir()
    base = ["java", f"-Xmx{JAVA_MEM}", "-XX:+UseSerialGC", "-cp", str(R8_JAR)]
    if variant == "plain":
        cmd = base + [
            "com.android.tools.r8.D8",
            "--release",
            "--thread-count",
            THREADS,
            "--min-api",
            str(MIN_API),
            "--lib",
            str(ANDROID_JAR),
            "--output",
            str(out),
            str(prog),
        ]
    else:
        cmd = base + [
            "com.android.tools.r8.R8",
            "--release",
            "--thread-count",
            THREADS,
            "--min-api",
            str(MIN_API),
            "--lib",
            str(ANDROID_JAR),
            "--output",
            str(out),
            "--pg-map-output",
            str(work / "mapping.txt"),
        ]
        for r in rule_files:
            cmd += ["--pg-conf", str(r)]
        if variant == "r8agg":
            agg = work / "aggressive.pro"
            agg.write_text(AGGRESSIVE)
            cmd += ["--pg-conf", str(agg)]
        cmd.append(str(prog))
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{cmd[5]} failed:\n{r.stderr[-4000:]}")
    return out


def ensure_keystore():
    if KEYSTORE.exists():
        return
    KEYSTORE.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "keytool",
            "-genkeypair",
            "-keystore",
            str(KEYSTORE),
            "-storepass",
            "android",
            "-keypass",
            "android",
            "-alias",
            "bench",
            "-keyalg",
            "RSA",
            "-keysize",
            "2048",
            "-validity",
            "10000",
            "-dname",
            "CN=sdklens bench",
        ],
        check=True,
        capture_output=True,
    )


def package(
    work: Path,
    out_apk: Path,
    base_apk: Path,
    dex_dir: Path,
    libs: list[Library],
    resources: dict[str, bytes],
):
    raw = work / "unsigned.apk"
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as zo:
        with zipfile.ZipFile(base_apk) as zb:
            for info in zb.infolist():
                zo.writestr(info, zb.read(info.filename))
        for p in sorted(dex_dir.glob("*.dex")):
            zo.write(p, p.name)
        done = set()
        for lib in libs:
            for so in lib.native_libs():
                n = f"lib/{ABI}/{so.name}"
                if n not in done:
                    done.add(n)
                    zo.write(so, n, compress_type=zipfile.ZIP_STORED)
            for n, p in lib.assets():
                if n not in done:
                    done.add(n)
                    zo.write(p, n)
        for n, data in sorted(resources.items()):
            if n not in done and not n.startswith(("lib/", "assets/")):
                zo.writestr(n, data)
    aligned = work / "aligned.apk"
    subprocess.run(
        [str(BUILD_TOOLS / "zipalign"), "-P", "16", "-f", "4", str(raw), str(aligned)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            str(BUILD_TOOLS / "apksigner"),
            "sign",
            "--ks",
            str(KEYSTORE),
            "--ks-pass",
            "pass:android",
            "--min-sdk-version",
            str(MIN_API),
            "--out",
            str(out_apk),
            str(aligned),
        ],
        check=True,
        capture_output=True,
    )


def build_apk(
    name: str,
    pkg: str,
    sdks: list[dict],
    negatives: list[dict],
    variant: str,
    decoys: list[str] = (),
    prefixes=None,
) -> dict:
    out_apk = APKS / f"{name}.apk"
    work = Path(tempfile.mkdtemp(prefix=f"{name}-", dir=ROOT / "work"))
    try:
        roots = sdks + negatives
        chosen, libs = fetch_closure(roots) if roots else ({}, [])
        modes = write_app(work, pkg, roots, libs, prefixes or {}, list(decoys))
        manifest = work / "AndroidManifest.xml"
        merge_manifests(
            pkg, [(lib.ga, lib.manifest) for lib in libs if lib.manifest], manifest, MIN_API
        )
        base_apk = work / "base.apk"
        aapt_rules = work / "aapt_rules.pro"
        r = subprocess.run(
            [
                str(BUILD_TOOLS / "aapt2"),
                "link",
                "-o",
                str(base_apk),
                "-I",
                str(ANDROID_JAR),
                "--manifest",
                str(manifest),
                "--proguard",
                str(aapt_rules),
                "--min-sdk-version",
                str(MIN_API),
                "--target-sdk-version",
                "35",
                "--version-code",
                "1",
                "--version-name",
                "1.0",
            ],
            capture_output=True,
            text=True,
        )
        if r.returncode != 0:
            raise RuntimeError(f"aapt2 link failed:\n{r.stderr[-3000:]}")
        prog, resources, jar_rules = program_jar(work, libs)
        rules = [DEFAULT_RULES] + write_rules(
            work / "rules",
            [("aapt2", aapt_rules.read_text())]
            + [
                (f"{lib.ga} {c.name}", c.read_text(encoding="utf-8", errors="replace"))
                for lib in libs
                for c in lib.consumer_rules
            ]
            + jar_rules,
        )
        dex_dir = dex(work, prog, variant, rules)
        package(work, out_apk, base_apk, dex_dir, libs, resources)
        truth = {
            "apk": out_apk.name,
            "package": pkg,
            "variant": variant,
            "sdks": [
                {
                    "id": s["id"],
                    "coord": s["coord"],
                    "version": chosen.get(":".join(split(s["coord"])[:2]), split(s["coord"])[2]),
                    "init": modes.get(s["id"]),
                }
                for s in sdks
            ],
            "negatives": [n["id"] for n in negatives],
            "decoys": list(decoys),
            "resolved": chosen,
            "dex_files": len(list(dex_dir.glob("*.dex"))),
            "size": out_apk.stat().st_size,
        }
        if variant != "plain" and (work / "mapping.txt").exists():
            truth["renamed_classes_pct"] = renamed_pct(work / "mapping.txt")
        return truth
    finally:
        shutil.rmtree(work, ignore_errors=True)


def renamed_pct(mapping: Path) -> float:
    total = renamed = 0
    for line in mapping.read_text(errors="replace").splitlines():
        if line.startswith((" ", "#")) or " -> " not in line:
            continue
        a, b = line.rstrip(":").split(" -> ")
        total += 1
        renamed += a != b
    return round(100.0 * renamed / total, 1) if total else 0.0


# ---------------------------------------------------------------------- plan
def plan(cfg: dict) -> list[dict]:
    sdks = cfg["sdk"]
    negs = cfg["negative"]
    jobs = []
    for i, s in enumerate(sdks):
        # aggressive R8 (-repackageclasses '' etc.) only for the first R8AGG_SUBSET SDKs: on
        # those it gave the same findings as plain R8 for every SDK
        variants = ("plain", "r8", "r8agg") if i < R8AGG_SUBSET else ("plain", "r8")
        for v in variants:
            jobs.append(
                {
                    "name": f"single-{s['id']}-{v}",
                    "pkg": "com.bench.app",
                    "sdks": [s],
                    "negatives": [],
                    "variant": v,
                    "kind": "single",
                }
            )
    rng = random.Random(SEED)
    for i in range(20):
        k = rng.randint(3, 6)
        mix = rng.sample(sdks, k)
        for v in ("plain", "r8"):
            jobs.append(
                {
                    "name": f"multi{i:02d}-{v}",
                    "pkg": "com.bench.app",
                    "sdks": mix,
                    "negatives": [negs[i % len(negs)]],
                    "variant": v,
                    "kind": "multi",
                }
            )
    for v in ("plain", "r8"):
        jobs.append(
            {
                "name": f"neg-libs-{v}",
                "pkg": "com.bench.app",
                "sdks": [],
                "negatives": negs,
                "variant": v,
                "kind": "negative",
            }
        )
        for n in negs:
            jobs.append(
                {
                    "name": f"neg-{n['id']}-{v}",
                    "pkg": "com.bench.app",
                    "sdks": [],
                    "negatives": [n],
                    "variant": v,
                    "kind": "negative",
                }
            )
    jobs.append(
        {
            "name": "decoy-own-plain",
            "pkg": "com.example.sentrylike",
            "sdks": [],
            "negatives": [negs[0]],
            "variant": "plain",
            "kind": "decoy",
            "decoys": ["com.example.sentrylike.core", "com.example.sentrylike.appsflyer"],
        }
    )
    jobs.append(
        {
            "name": "decoy-prefix-plain",
            "pkg": "com.bench.decoy",
            "sdks": [],
            "negatives": [negs[0]],
            "variant": "plain",
            "kind": "decoy",
            "decoys": DECOY_PACKAGES,
        }
    )
    jobs.append(
        {
            "name": "decoy-prefix-sentry-plain",
            "pkg": "com.bench.decoy",
            "sdks": [s for s in sdks if s["id"] == "sentry"],
            "negatives": [],
            "variant": "plain",
            "kind": "decoy",
            "decoys": DECOY_PACKAGES,
        }
    )
    return jobs


def root_sets(cfg: dict) -> list[list[dict]]:
    """Each different set of root libraries that some app is built from."""
    sets = {}
    for j in plan(cfg):
        roots = j["sdks"] + j["negatives"]
        sets[tuple(r["id"] for r in roots)] = roots
    for s in cfg["sdk"] + cfg["negative"]:
        sets.setdefault((s["id"],), [s])
    return [r for r in sets.values() if r]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "lock", "build", "plan", "probe"])
    ap.add_argument("--only", nargs="*", help="job names (or substrings) to build")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    cfg = load_config()
    for d in (M2, EXTRACT, APKS, ROOT / "work"):
        d.mkdir(parents=True, exist_ok=True)

    if args.cmd == "lock":
        global _LOCK
        _LOCK = Lock(LOCK_FILE, updating=True)
        for roots in root_sets(cfg):
            fetch_closure(roots)
        _LOCK.save()
        n = len(_LOCK.files)
        print(f"{LOCK_FILE.name}: {n} files, {len(_LOCK.ranges)} version ranges")
        return

    if args.cmd == "fetch":
        pinned(R8_URL, R8_SHA256, R8_JAR)
        report = {}
        for s in cfg["sdk"] + cfg["negative"]:
            try:
                chosen, libs = fetch_closure([s])
                size = sum(lib.path.stat().st_size for lib in libs)
                report[s["id"]] = {"artifacts": len(libs), "bytes": size}
                print(f"{s['id']:28s} {len(libs):3d} artifacts {size / 1e6:7.1f} MB", flush=True)
            except Exception as e:  # noqa: BLE001
                report[s["id"]] = {"error": str(e)}
                print(f"{s['id']:28s} ERROR {e}", flush=True)
        m2 = sum(p.stat().st_size for p in M2.rglob("*") if p.is_file())
        print(f"m2 cache: {m2 / 1e6:.1f} MB")
        (ROOT / "fetch.json").write_text(json.dumps(report, indent=1))
        if any("error" in r for r in report.values()):
            sys.exit("fetch failed for some SDKs")
        return

    if args.cmd == "probe":
        # compile each init snippet alone and show why it fails
        for s in cfg["sdk"] + cfg["negative"]:
            if args.only and s["id"] not in args.only:
                continue
            _, libs = fetch_closure([s])
            with tempfile.TemporaryDirectory(dir=ROOT / "work") as tmp:
                d = Path(tmp) / "src" / "com/bench/init"
                d.mkdir(parents=True)
                (d / "Init_x.java").write_text(INIT_TMPL.format(name="x", body=s.get("init", "")))
                ok, err = javac(
                    Path(tmp) / "src", Path(tmp) / "out", [j for lib in libs for j in lib.jars]
                )
            print(f"{s['id']:24s} {'ok' if ok else 'FAIL'}")
            if not ok:
                print(
                    "    "
                    + "\n    ".join(
                        line
                        for line in err.splitlines()
                        if "error" in line or "symbol" in line or "location" in line
                    )[:1500]
                )
        return

    jobs = plan(cfg)
    if args.cmd == "plan":
        for j in jobs:
            print(j["name"], [s["id"] for s in j["sdks"]], [n["id"] for n in j["negatives"]])
        return
    if args.only:
        jobs = [j for j in jobs if any(o == j["name"] or o in j["name"] for o in args.only)]
    pinned(R8_URL, R8_SHA256, R8_JAR)
    ensure_keystore()
    prefixes = registry_prefixes()
    truth_path = ROOT / "truth.json"
    truth = json.loads(truth_path.read_text()) if truth_path.exists() else {}
    planned = {j["name"] for j in plan(cfg)}
    truth = {k: v for k, v in truth.items() if k in planned}

    def run(j):
        if not args.force and j["name"] in truth and (APKS / f"{j['name']}.apk").exists():
            return j["name"], truth[j["name"]], None
        try:
            t = build_apk(
                j["name"],
                j["pkg"],
                j["sdks"],
                j["negatives"],
                j["variant"],
                j.get("decoys", ()),
                prefixes,
            )
            t["kind"] = j["kind"]
            return j["name"], t, None
        except Exception as e:  # noqa: BLE001
            return j["name"], None, str(e)

    errors = {}
    with ThreadPoolExecutor(args.jobs) as ex:
        for name, t, err in ex.map(run, jobs):
            if err:
                errors[name] = err
                print(f"FAIL {name}: {err.splitlines()[0] if err else ''}", flush=True)
            else:
                truth[name] = t
                modes = ",".join(f"{s['id']}={s['init'].split(':')[0]}" for s in t["sdks"])
                print(f"ok   {name} {t['size'] / 1e6:.1f} MB {modes}", flush=True)
                truth_path.write_text(json.dumps(truth, indent=1, sort_keys=True))
    (ROOT / "build_errors.json").write_text(json.dumps(errors, indent=1))
    print(f"built {len(truth)} total, {len(errors)} failed")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
