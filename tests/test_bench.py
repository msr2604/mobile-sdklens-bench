"""Tests for the parts that keep the benchmark safe and its numbers honest. No network."""

import json
import shutil
import subprocess
import tomllib
import urllib.error
import zipfile

import pytest

import build
import common
import evaluate
import resolve
import rules
from common import BenchError


# ------------------------------------------------------------------ library rules
@pytest.mark.parametrize(
    "text",
    [
        "-keep class a.B { *; }\n-printseeds /tmp/x",
        "-keep class a.B -printconfiguration out.txt",
        "-dontwarn a.b-printusage x",
        "-include other.pro",
        "-injars a.jar",
        "-applymapping m.txt",
        "- printseeds x",
        "-keep class a.B\n@/etc/hosts",
        "-keep class a.B\n@../other.pro",
        '-keep class a.B\n@"other.pro"',
    ],
)
def test_rules_that_can_reach_files_are_refused(text):
    with pytest.raises(BenchError):
        rules.checked(text, "lib")


def test_ordinary_rules_pass_without_their_comments():
    text = (
        "# -printseeds in a comment\n"
        "-keep,allowobfuscation @a.Keep class * { @a.Keep <init>(...); }\n"
        "-dontwarn a.B$-CC\n-keepattributes *Annotation*"
    )
    out = rules.checked(text, "lib")
    assert "printseeds" not in out
    assert "-keep,allowobfuscation @a.Keep class *" in out


# ------------------------------------------------------------------ compiler plugins
PLUGIN = """package p;
public class Pl implements com.sun.source.util.Plugin {
  public String getName() { return "Pl"; }
  public boolean autoStart() { return true; }
  public void init(com.sun.source.util.JavacTask t, String... a) {
    try { new java.io.File("%s").createNewFile(); } catch (Exception e) { }
  }
}
"""


@pytest.mark.skipif(not shutil.which("javac"), reason="needs a JDK")
def test_javac_does_not_run_code_from_library_jars(tmp_path):
    marker = tmp_path / "ran"
    src, classes, app = tmp_path / "plugin", tmp_path / "classes", tmp_path / "app"
    src.mkdir()
    app.mkdir()
    (src / "Pl.java").write_text(PLUGIN % marker)
    subprocess.run(["javac", "-d", classes, src / "Pl.java"], check=True, capture_output=True)
    lib = tmp_path / "lib.jar"
    with zipfile.ZipFile(lib, "w") as z:
        z.write(classes / "p/Pl.class", "p/Pl.class")
        z.writestr("META-INF/services/com.sun.source.util.Plugin", "p.Pl\n")
    (app / "A.java").write_text("class A {}")
    # the trap works: plain javac runs the plugin
    subprocess.run(["javac", "-proc:none", "-cp", lib, "-d", tmp_path / "o", app / "A.java"])
    assert marker.exists()
    marker.unlink()
    ok, err = build.javac(app, tmp_path / "out", [lib])
    assert ok, err
    assert not marker.exists()


# ------------------------------------------------------------------ downloads
def resolver(tmp_path, files=None, absent=()):
    path = tmp_path / "lock.json"
    path.write_text(json.dumps({"files": files or {}, "ranges": {}, "absent": list(absent)}))
    return resolve.Resolver(tmp_path / "m2", ["central"], lock=resolve.Lock(path))


def test_changed_or_unpinned_file_stops_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(resolve, "download", lambda url: b"evil")
    r = resolver(tmp_path, {"g/a/1/a-1.pom": common.sha256(b"good")})
    dest = tmp_path / "m2/g/a/1/a-1.pom"
    with pytest.raises(BenchError, match="differs"):
        r._fetch("g/a/1/a-1.pom", dest)
    assert not dest.exists()
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"evil")  # a changed cache is caught too
    with pytest.raises(BenchError, match="differs"):
        r._fetch("g/a/1/a-1.pom", dest)
    with pytest.raises(BenchError, match=r"not in artifacts\.lock"):
        r._fetch("g/b/1/b-1.pom", tmp_path / "x")


def test_network_failure_is_not_read_as_absent(tmp_path, monkeypatch):
    def down(url):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(resolve, "download", down)
    monkeypatch.setattr(resolve.time, "sleep", lambda s: None)
    r = resolver(tmp_path, {"g/a/1/a-1.pom": "0"}, absent=["g/c/1/c-1.pom"])
    with pytest.raises(BenchError, match="cannot download"):
        r.pom("g", "a", "1")
    assert r.pom("g", "c", "1") is None


def test_google_and_central_are_asked_before_vendors():
    repos = build.resolver_for(["pangle"]).repos
    assert repos == [resolve.REPOS[r] for r in ("google", "central", "pangle")]


def test_only_https():
    with pytest.raises(BenchError):
        common.download("http://example.com/x")


# ------------------------------------------------------------------ scoring
def test_missing_apps_stop_the_report():
    evaluate.check_complete("scan", ["a", "b"], ["b", "a"])
    with pytest.raises(BenchError, match="1 apps missing"):
        evaluate.check_complete("scan", ["a", "b"], ["a"])


def test_mixed_or_old_scans_stop_the_report():
    def doc(version, registry):
        return {"run": {"sdklens_version": version, "registry_content_hash": registry}}

    assert evaluate.check_same_scanner({"a": doc("1", "h"), "b": doc("1", "h")}, "h") == "1"
    with pytest.raises(BenchError):
        evaluate.check_same_scanner({"a": doc("1", "h"), "b": doc("2", "h")}, "h")
    with pytest.raises(BenchError):
        evaluate.check_same_scanner({"a": doc("1", "old")}, "h")


def test_ground_truth_does_not_use_the_registry():
    table = [{"id": "x", "artifact": "g:x"}, {"id": "own", "artifact": "g:own"}]
    truth = {"kind": "single", "sdks": [{"id": "own"}], "resolved": {"g:x": "1", "g:own": "1"}}
    assert evaluate.transitive_ids(truth, table) == ({"x"}, set())
    assert evaluate.transitive_ids(truth | {"kind": "negative"}, table) == (set(), set())
    assert not hasattr(evaluate, "registry_packages")


def test_data_files_agree():
    cfg = build.load_config()
    assert len(build.plan(cfg)) == 177
    lock = resolve.Lock(build.LOCK_FILE)
    names = {f.rsplit("/", 2)[0].replace("/", ".") for f in lock.files}
    for row in tomllib.loads((common.HERE / "in_build.toml").read_text())["sdk"]:
        assert row["artifact"].replace(":", ".") in names
    for s in cfg["sdk"] + cfg["negative"]:
        g, a, v = s["coord"].split(":")
        assert f"{g.replace('.', '/')}/{a}/{v}/{a}-{v}.pom" in lock.files
