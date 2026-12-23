"""A small Maven resolver for the benchmark: reads POMs, follows runtime dependencies and
downloads the AAR/JAR files. No Gradle.

Rules (a simplified Gradle):
- scopes compile and runtime are followed; test, provided, system and optional are not;
- parent POMs give properties, dependencyManagement and dependencies; `import` BOMs are read;
- exclusions are honoured along their path;
- a version conflict picks the highest version (Gradle's default), and the graph is walked
  again until the choice is stable;
- `[1.2.3]` means exactly 1.2.3; other ranges pick the newest version that fits.

Everything is cached under <cache>/<group path>/<artifact>/<version>/.

artifacts.lock.json pins the result: the SHA-256 of every file, the version each open range
resolved to, and the paths no repository has. With a lock, a file that is not in it or whose
bytes differ stops the run. A network failure always stops it; it is never read as "absent".
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.error
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from common import BenchError, download, sha256

REPOS = {
    "central": "https://repo1.maven.org/maven2",
    "google": "https://dl.google.com/dl/android/maven2",
    "huawei": "https://developer.huawei.com/repo",
    "pangle": "https://artifact.bytedance.com/repository/pangle",
    "mintegral": "https://dl-maven-android.mintegral.com/repository/mbridge_android_sdk_oversea",
    "ironsource": "https://android-sdk.is.com",
    "getui": "https://mvn.getui.com/nexus/content/repositories/releases",
    "applovin": "https://artifacts.applovin.com/android",
}

_PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")


def _safe(*parts: str) -> bool:
    """Maven coordinates come from downloaded POMs: allow only plain names, so a crafted value
    such as `../../x` can never steer a cache path."""
    return all(_PART.fullmatch(p or "") and ".." not in p for p in parts)


def _key(g: str, a: str) -> str:
    return f"{g}:{a}"


def version_key(v: str) -> tuple:
    parts = re.split(r"[.\-+]", v)
    out = []
    for p in parts:
        if p.isdigit():
            out.append((1, int(p), ""))
        else:
            # qualifiers sort before release numbers; "final"/"release" equal to nothing
            out.append((0, 0, p.lower()))
    return tuple(out)


def is_stable(v: str) -> bool:
    return not re.search(r"(alpha|beta|rc|snapshot|dev|preview|eap|-m\d|milestone)", v, re.I)


class Lock:
    """The pinned files, ranges and absent paths. `updating` records instead of checking."""

    def __init__(self, path: Path, updating: bool = False):
        self.path, self.updating = path, updating
        d = {} if updating else json.loads(path.read_text())
        self.files: dict[str, str] = d.get("files", {})
        self.ranges: dict[str, str] = d.get("ranges", {})
        self.absent: set[str] = set(d.get("absent", []))
        self.verified: set[str] = set()

    def save(self) -> None:
        d = {"files": self.files, "ranges": self.ranges, "absent": sorted(self.absent)}
        self.path.write_text(json.dumps(d, indent=1, sort_keys=True) + "\n")

    def check(self, rel: str, data: bytes) -> None:
        if self.updating:
            self.files[rel] = sha256(data)
        elif self.files.get(rel) != sha256(data):
            raise BenchError(f"SHA-256 differs from artifacts.lock.json: {rel}")
        self.verified.add(rel)


@dataclass
class Dep:
    group: str
    artifact: str
    version: str | None
    scope: str = "compile"
    optional: bool = False
    type: str = "jar"
    classifier: str | None = None
    exclusions: frozenset = frozenset()


@dataclass
class Pom:
    group: str
    artifact: str
    version: str
    packaging: str
    props: dict
    managed: dict  # "g:a" -> version
    deps: list[Dep] = field(default_factory=list)


class Resolver:
    def __init__(
        self, cache: Path, repos: list[str] | None = None, log=print, lock: Lock | None = None
    ):
        self.cache = cache
        self.lock = lock
        self.repos = [REPOS[r] for r in (repos or ["google", "central"])]
        self.poms: dict[tuple, Pom] = {}
        self.repo_of: dict[str, str] = {}
        self.log = log

    # ------------------------------------------------------------------ fetching
    def _fetch(self, rel: str, dest: Path, ga: str | None = None, pin: bool = True) -> Path | None:
        """The cached or downloaded file; None when no repository has it. BenchError when that
        cannot be told (network failure) or the lock disagrees."""
        lock = self.lock if pin else None
        if lock:
            if rel in lock.absent:
                return None
            if not lock.updating and rel not in lock.files:
                raise BenchError(f"not in artifacts.lock.json (run `build.py lock`): {rel}")
        if dest.exists() and dest.stat().st_size > 0:
            if lock and rel not in lock.verified:
                lock.check(rel, dest.read_bytes())
            return dest
        repos = list(self.repos)
        if ga and ga in self.repo_of:
            repos.remove(self.repo_of[ga])
            repos.insert(0, self.repo_of[ga])
        for repo in repos:
            data = self._get(f"{repo}/{rel}")
            if data is None:
                continue
            if lock:
                lock.check(rel, data)
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(f"{dest.name}.{os.getpid()}.{threading.get_ident()}.part")
            tmp.write_bytes(data)
            os.replace(tmp, dest)
            if ga:
                self.repo_of[ga] = repo
            return dest
        if lock:
            if not lock.updating:
                raise BenchError(f"no repository has this pinned file any more: {rel}")
            lock.absent.add(rel)
        return None

    @staticmethod
    def _get(url: str) -> bytes | None:
        """The body, or None when the repository says it does not have it (vendor repositories
        answer 400, 401 or 403 for that)."""
        error: Exception | None = None
        for attempt in range(3):
            try:
                return download(url)
            except urllib.error.HTTPError as e:
                if e.code in (404, 403, 401, 400):
                    return None
                error = e
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                error = e
            time.sleep(1 + attempt)
        raise BenchError(f"cannot download {url}: {error}")

    def _dir(self, g: str, a: str, v: str) -> Path:
        return self.cache / g.replace(".", "/") / a / v

    def versions(self, g: str, a: str) -> list[str]:
        if not _safe(g, a):
            return []
        rel = f"{g.replace('.', '/')}/{a}/maven-metadata.xml"
        dest = self.cache / g.replace(".", "/") / a / "maven-metadata.xml"
        p = self._fetch(rel, dest, _key(g, a), pin=False)
        if not p:
            return []
        root = ET.parse(p).getroot()
        return [v.text.strip() for v in root.iter("version") if v.text]

    def latest_stable(self, g: str, a: str) -> str | None:
        vs = [v for v in self.versions(g, a) if is_stable(v)]
        return max(vs, key=version_key) if vs else None

    # ------------------------------------------------------------------ POMs
    def pom(self, g: str, a: str, v: str) -> Pom | None:
        k = (g, a, v)
        if k in self.poms:
            return self.poms[k]
        self.poms[k] = None  # until parsed: a parent cycle ends here instead of recursing
        if not _safe(g, a, v):
            return None
        rel = f"{g.replace('.', '/')}/{a}/{v}/{a}-{v}.pom"
        p = self._fetch(rel, self._dir(g, a, v) / f"{a}-{v}.pom", _key(g, a))
        if not p:
            self.poms[k] = None
            return None
        txt = p.read_text(encoding="utf-8", errors="replace")
        try:
            root = ET.fromstring(txt.strip().encode())
        except ET.ParseError:
            self.poms[k] = None
            return None
        for el in root.iter():
            if isinstance(el.tag, str):
                el.tag = el.tag.rsplit("}", 1)[-1]

        def t(el, name, default=None):
            x = el.find(name)
            return x.text.strip() if x is not None and x.text else default

        props: dict = {}
        managed: dict = {}
        deps: list[Dep] = []
        parent = root.find("parent")
        if parent is not None:
            pp = self.pom(t(parent, "groupId"), t(parent, "artifactId"), t(parent, "version"))
            if pp:
                props.update(pp.props)
                managed.update(pp.managed)
                deps.extend(pp.deps)
        props.update(
            {
                "project.groupId": g,
                "project.artifactId": a,
                "project.version": v,
                "pom.version": v,
                "version": v,
                "groupId": g,
            }
        )
        if parent is not None:
            props["project.parent.version"] = t(parent, "version")
            props["project.parent.groupId"] = t(parent, "groupId")
        pe = root.find("properties")
        if pe is not None:
            for c in pe:
                props[c.tag] = (c.text or "").strip()

        def sub(s):
            if s is None:
                return None
            for _ in range(5):
                n = re.sub(r"\$\{([^}]+)\}", lambda m: props.get(m.group(1), m.group(0)), s)
                if n == s:
                    break
                if len(n) > 10_000:
                    raise BenchError(f"property expansion too long in {g}:{a}:{v}")
                s = n
            return s

        def parse_dep(d) -> Dep:
            excl = frozenset(
                (sub(t(e, "groupId", "*")), sub(t(e, "artifactId", "*")))
                for e in d.findall("exclusions/exclusion")
            )
            return Dep(
                sub(t(d, "groupId")),
                sub(t(d, "artifactId")),
                sub(t(d, "version")),
                sub(t(d, "scope", "compile")),
                sub(t(d, "optional", "false")) == "true",
                sub(t(d, "type", "jar")),
                sub(t(d, "classifier")),
                excl,
            )

        for d in root.findall("dependencyManagement/dependencies/dependency"):
            dep = parse_dep(d)
            if dep.scope == "import" and dep.type == "pom" and dep.version:
                bom = self.pom(
                    dep.group, dep.artifact, self.pick(dep.group, dep.artifact, dep.version)
                )
                if bom:
                    for kk, vv in bom.managed.items():
                        managed.setdefault(kk, vv)
            elif dep.version:
                managed[_key(dep.group, dep.artifact)] = dep.version
        own = [parse_dep(d) for d in root.findall("dependencies/dependency")]
        # a child's dependency replaces the parent's one for the same coordinates
        own_keys = {_key(d.group, d.artifact) for d in own}
        deps = [d for d in deps if _key(d.group, d.artifact) not in own_keys] + own
        for d in deps:
            if not d.version:
                d.version = managed.get(_key(d.group, d.artifact))
        pom = Pom(g, a, v, sub(t(root, "packaging", "jar")), props, managed, deps)
        self.poms[k] = pom
        return pom

    def pick(self, g: str, a: str, spec: str) -> str:
        spec = spec.strip()
        if not spec or spec[0] not in "[(":
            return spec
        m = re.fullmatch(r"\[([^,\]]+)\]", spec)
        if m:
            return m.group(1).strip()
        m = re.fullmatch(r"([\[(])([^,]*),([^\])]*)([\])])", spec)
        if not m:
            return spec.strip("[]()").split(",")[0]
        lo_inc, lo, hi, hi_inc = (
            m.group(1) == "[",
            m.group(2).strip(),
            m.group(3).strip(),
            m.group(4) == "]",
        )
        key = f"{g}:{a} {spec}"
        if self.lock and not self.lock.updating:
            if key not in self.lock.ranges:
                raise BenchError(f"version range not in artifacts.lock.json: {key}")
            return self.lock.ranges[key]
        chosen = self._newest(g, a, lo, lo_inc, hi, hi_inc)
        if self.lock:
            self.lock.ranges[key] = chosen
        return chosen

    def _newest(self, g: str, a: str, lo: str, lo_inc: bool, hi: str, hi_inc: bool) -> str:
        cands = []
        for v in self.versions(g, a):
            vk = version_key(v)
            if lo and (vk < version_key(lo) or (vk == version_key(lo) and not lo_inc)):
                continue
            if hi and (vk > version_key(hi) or (vk == version_key(hi) and not hi_inc)):
                continue
            cands.append(v)
        stable = [v for v in cands if is_stable(v)] or cands
        if stable:
            return max(stable, key=version_key)
        return lo or hi

    # ------------------------------------------------------------------ graph
    def resolve(self, roots: list[tuple[str, str, str]]) -> dict[str, str]:
        """Return {"g:a": version} for the roots and their runtime dependencies."""
        chosen: dict[str, str] = {}
        for _ in range(30):
            changed = False
            seen: set[str] = set()
            stack = [(g, a, v, frozenset()) for g, a, v in roots]
            for g, a, v in roots:
                chosen.setdefault(_key(g, a), v)
            while stack:
                g, a, v, excl = stack.pop()
                k = _key(g, a)
                v = chosen.get(k, v)
                if k in seen:
                    continue
                seen.add(k)
                pom = self.pom(g, a, v)
                if pom is None:
                    continue
                for d in pom.deps:
                    if d.scope not in ("compile", "runtime") or d.optional or not d.version:
                        continue
                    if d.type not in ("jar", "aar", "bundle", None):
                        continue
                    if d.classifier:
                        continue
                    if (
                        (d.group, d.artifact) in excl
                        or (d.group, "*") in excl
                        or ("*", "*") in excl
                    ):
                        continue
                    dv = self.pick(d.group, d.artifact, d.version)
                    dk = _key(d.group, d.artifact)
                    cur = chosen.get(dk)
                    if cur is None or version_key(dv) > version_key(cur):
                        if cur is not None and dk in seen:
                            changed = True
                        chosen[dk] = dv
                    stack.append((d.group, d.artifact, chosen[dk], excl | d.exclusions))
            # drop entries no longer reachable
            chosen = {k: v for k, v in chosen.items() if k in seen}
            if not changed:
                return chosen
        return chosen

    def artifact(self, g: str, a: str, v: str) -> Path | None:
        """Download the AAR or JAR for g:a:v; None for POM-only modules."""
        if not _safe(g, a, v):
            return None
        pom = self.pom(g, a, v)
        packaging = (pom.packaging if pom else "jar") or "jar"
        exts = ["aar", "jar"] if packaging == "aar" else ["jar", "aar"]
        if packaging == "pom":
            exts = ["jar", "aar"]
        d = self._dir(g, a, v)
        for ext in exts:
            p = self._fetch(
                f"{g.replace('.', '/')}/{a}/{v}/{a}-{v}.{ext}", d / f"{a}-{v}.{ext}", _key(g, a)
            )
            if p:
                return p
        return None


if __name__ == "__main__":
    cache = Path(sys.argv[1])
    coord = sys.argv[2]
    repos = sys.argv[3].split(",") if len(sys.argv) > 3 else None
    g, a, v = coord.split(":")
    r = Resolver(cache, repos)
    if v == "latest":
        v = r.latest_stable(g, a)
    out = r.resolve([(g, a, v)])
    print(json.dumps(out, indent=1, sort_keys=True))
