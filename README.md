# sdklens ground-truth benchmark

Small Android apps, built on purpose with known commercial SDKs at pinned versions, then scanned
by [sdklens](https://github.com/msr2604/mobile-sdklens). Because we know what is in each app, we
can count what sdklens finds, misses and gets wrong.

- **Latest tables:** [published/tables.md](published/tables.md).
- **How to read them, and their limits:** sdklens's
  [accuracy page](https://github.com/msr2604/mobile-sdklens/blob/main/docs/accuracy-details.md).

This repository holds no SDK files and no built apps. Everything downloaded or built goes to
`$SDKLENS_BENCH` (default `~/sdklens-bench`). See [NOTICE](NOTICE) for vendor terms.

## Files

| File | What it does |
|---|---|
| `sdks.toml` | The SDKs: registry id, one Maven coordinate at an exact version, its repository, and a Java `init` call. Plus libraries that are not in the registry, for negative apps |
| `in_build.toml` | SDKs that other SDKs bring along, reviewed by hand (see "Ground truth") |
| `artifacts.lock.json` | The SHA-256 of every POM, AAR and JAR, and the version each open range resolved to |
| `resolve.py` | A small Maven resolver: POMs, parents, BOM imports, exclusions, version ranges; highest version wins (as in Gradle). Downloads to `m2/` and checks the lock file |
| `manifest.py` | A minimal manifest merger (library manifests into the app's) |
| `rules.py` | Refuses library R8 rules that could read or write files |
| `proguard-defaults.pro` | Default keep rules for R8 builds (the parts of AGP's defaults that matter here) |
| `build.py` | `fetch` (download), `probe` (check each `init` compiles), `plan` (list the APKs), `build` (make them), `lock` (pin new versions) |
| `evaluate.py` | `scan` (`sdklens batch`), `source` (scan with a synthetic `gradle.lockfile`), `exodus` (Exodus-style detection), `report` (tables) |
| `ios_bundles.py` | iOS bundle-structure test: vendor dynamic frameworks in a synthetic `.app` folder |
| `fdroid_eval.py` | False-positive control on a local F-Droid corpus that is **not published**; you cannot run it without your own |
| `origin_counts.py` | How many benchmark SDKs have a country on the DOJ list in their registry facts |
| `common.py` | Paths, registry choice, pinned downloads |

## Requirements

- Python 3.12 or newer, on macOS or Linux.
- A JDK, 17 or newer (`javac`, `java`, `keytool`). Tested with 17.
- Android SDK with `platforms/android-35` and `build-tools/36.0.0`. The scripts look in
  `~/Library/Android/sdk` on macOS and `~/Android/Sdk` on Linux; `ANDROID_HOME` overrides that.
- `unzip`, for the iOS test only.
- About 1.5 GB of free disk.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt   # sdklens, at the version behind the published tables
```

## Run

```sh
python build.py fetch            # R8 and about 300 MB of AAR/JAR files
python build.py probe            # every init snippet should say "ok"
python build.py build --jobs 2   # 177 APKs; R8 takes most of the time
python evaluate.py scan
python evaluate.py source
python evaluate.py exodus        # optional, needs exodus/trackers.json (see below)
python evaluate.py report        # results/tables.md, results/summary.json, results/rows.json
python ios_bundles.py
```

`report` stops with an error when an app was not built or scanned, or when scans were made with
different versions of sdklens or its registry. A dropped app would change every rate.

The `exodus` step compares sdklens with Exodus-style detection. Download Exodus Privacy's
public tracker list yourself, under its own licence, and save it as
`$SDKLENS_BENCH/exodus/trackers.json`. The bench reads its signatures at run time only. This
repository never stores or redistributes them. The SHA-256 of the list behind the published
tables is in `published/summary.json`.

`SDKLENS_REGISTRY` points scanning and scoring at another registry folder. `BENCH_JAVA_MEM`
(default `3g`) and `BENCH_THREADS` (default `3`) bound D8/R8.

## Safety

The build feeds files from eight Maven repositories to `javac` and R8. So:

- every file must match its SHA-256 in `artifacts.lock.json` (R8 and the iOS zips have theirs in
  the scripts), and only https is used;
- Google Maven and Maven Central are asked before a vendor's repository;
- `javac` gets an empty `-processorpath`, or it would run compiler plugins found in library jars;
- library R8 rules may use only the options in `rules.py`, because others can write files.

The built apps are only scanned, never run. To change a version, edit `sdks.toml`, run
`python build.py lock`, and review the diff and `in_build.toml`.

## How one APK is made

1. Resolve the SDK coordinates and their runtime dependencies (scopes compile and runtime;
   optional, test and provided are not followed). Several SDKs in one app share one
   resolution, so a shared dependency takes the highest requested version.
2. Write a `MainActivity` whose `onCreate` calls each SDK's `init` snippet (each in its own
   class, wrapped in try/catch). Compile with `javac -source 11 -target 11` against
   `android.jar` and the library jars. A snippet that does not compile against the pinned
   version is replaced by a reference to one public class under the SDK's registry package;
   `truth.json` records which (`init`: `snippet` or `class-ref:<class>`).
3. Merge the library manifests into the app manifest and link it with `aapt2` (which also
   writes keep rules for the manifest's components).
4. Put the app classes and all library classes into one jar (first definition wins) and dex it:
   - `plain`: D8 `--release`, no shrinking (a release build with `minifyEnabled false`);
   - `r8`: R8 `--release` in full mode with the libraries' consumer rules (`proguard.txt` in
     AARs and `META-INF/com.android.tools/r8*` or `META-INF/proguard` in jars), aapt2's
     rules and `proguard-defaults.pro`;
   - `r8agg`: as `r8` plus `-repackageclasses ''`, `-allowaccessmodification` and
     `-overloadaggressively` (first 18 SDKs only).
5. Add `lib/arm64-v8a/*.so` from the AARs (another ABI only when an AAR has no arm64-v8a),
   AAR `assets/`, and the Java resources of the jars (`META-INF/*.version`,
   `*.properties`, ...), as AGP would. `zipalign -P 16`, then `apksigner` with a throwaway key.

## The apps

- `single-<sdk>-<variant>`: one SDK. Variants plain and r8 for every SDK; r8agg for the first 18.
- `multiNN-<variant>`: 20 mixes of 3 to 6 SDKs drawn with `random.Random(2026)`, plus one
  library that is not in the registry each; plain and r8.
- `neg-*`: only libraries that are not in the registry (okhttp 4.12.0, Glide 5.0.10, AppCompat 1.8.0), plain and r8.
- `decoy-own-plain`: the app's own package is `com.example.sentrylike`, with app classes in
  `com.example.sentrylike.appsflyer`.
- `decoy-prefix-plain`: app classes in packages that share a *string* prefix but not a
  package prefix with registry SDKs (`io.sentryx.client`, `com.my.targeting.engine`,
  `com.qq.ex.widget`, ...). `decoy-prefix-sentry-plain` adds the real Sentry SDK to the same.

## Ground truth

`truth.json` has, per APK: the declared SDKs with the version actually resolved, how each was
called (`init`), the other libraries, the decoy packages, the whole resolved dependency
closure, and for R8 builds the share of classes R8 renamed (from its mapping file).

The evaluator counts, per APK:
- **declared** SDKs: must be found (a miss is a false negative);
- **transitive** SDKs: SDKs that a declared one brings along, as a dependency
  (`play-services-ads` brings `user-messaging-platform`) or as a copy in its own files (ad SDKs
  ship IAB Open Measurement as `com.iab.omid.library.<partner>`). They are in the build, so
  finding them is correct, but R8 may legitimately remove them; they count neither as false
  positives nor as misses and are reported apart;
- anything else found is a **false positive**.

The transitive SDKs come from `in_build.toml`, which was reviewed by hand. The sdklens registry
is not asked what is in an app: it is what is being tested. Negative and decoy apps have no
transitive SDKs, so any finding there that was not declared is a false positive.

## Limits

- No real app code. A real app calls more of an SDK than one init call, and has its own
  manifest entries for SDKs (API keys in `<meta-data>`, for example `io.branch.sdk.BranchKey`
  or `com.google.android.gms.ads.APPLICATION_ID`). The synthetic apps do not add those keys,
  so after R8 they are a lower bound on what sdklens has to work with.
- Library Android resources are not compiled. Manifest attributes pointing at library
  resources are dropped, and no R classes are generated (R8 runs with `-ignorewarnings`).
- A few dependencies are in no repository we could read (listed as `absent` in the lock file),
  so those classes are missing from the apps.
- The SDKs are ones that public Maven repositories offer, at one version each. Most of the
  registry's SDKs have no test app.
- Rebuilt apps are not always byte-identical: D8 writes one DEX file of some large apps
  differently from run to run, with the same classes in it.
- `resolve.py` reads POMs, not Gradle module metadata. Kotlin Multiplatform modules whose
  JVM jar is empty (okhttp 5) are not resolved to their Android variant.
- The manifest merger is not AGP's: no `tools:replace`/`tools:node` merge rules beyond
  `remove`, no placeholders other than `${applicationId}`.
- R8 is one version (9.5.34) with one set of default rules. Real builds vary.
- No ProGuard (pre-R8) builds, no DexGuard or commercial obfuscators, no string encryption,
  no packers.
- iOS: `ios_bundles.py` only places vendor dynamic frameworks in a `.app` folder. Nothing is
  linked, there is no main executable, and statically linked SDKs are not tested.
