# sdklens ground-truth benchmark

Synthetic Android apps that contain known commercial SDKs at pinned versions, built without
Gradle, then scanned by sdklens. The F-Droid corpus cannot measure this: it has no ad SDKs and
no CN/RU SDKs. Results and their reading are in sdklens's
[docs/accuracy.md](https://github.com/msr2604/mobile-sdklens/blob/main/docs/accuracy.md).
This repository was split out of [sdklens](https://github.com/msr2604/mobile-sdklens) with its
history.

Nothing downloaded or built is stored in this repository. Everything goes to
`$SDKLENS_BENCH` (default `~/sdklens-bench`).

## Files

| File | What it does |
|---|---|
| `sdks.toml` | The SDKs: registry id, one Maven coordinate at an exact version, its repository, and a Java `init` call. Plus non-tracker libraries for negative apps |
| `resolve.py` | A small Maven resolver: POMs, parents, BOM imports, exclusions, version ranges; highest version wins (as in Gradle). Downloads AAR/JAR files to `m2/` |
| `manifest.py` | A minimal manifest merger (library manifests into the app's) |
| `proguard-defaults.pro` | Default keep rules for R8 builds (the parts of AGP's defaults that matter here) |
| `build.py` | `fetch` (download every SDK), `probe` (check each `init` compiles), `plan` (list the APKs), `build` (make them) |
| `evaluate.py` | `scan` (`sdklens batch`), `source` (scan with a synthetic `gradle.lockfile`), `exodus` (Exodus-style detection), `report` (tables) |
| `ios_bundles.py` | iOS bundle-structure test: vendor dynamic frameworks in a synthetic `.app` folder |
| `fdroid_eval.py` | False-positive control and framework package recovery on the local F-Droid corpus |
| `scan-config.toml` | sdklens config for benchmark scans: no reports (they do not change findings) |

## Requirements

- Python 3.12+ with sdklens installed (`pip install -e ../mobile-sdklens` from a checkout).
  The scripts read the registry of the installed sdklens; `SDKLENS_REGISTRY` points at
  another registry folder.
- A JDK (`javac`, `java`, `keytool`).
- Android SDK: `platforms/android-35/android.jar`, `build-tools/36.0.0` (`aapt2`, `zipalign`,
  `apksigner`). `ANDROID_HOME` overrides `~/Library/Android/sdk`.
- R8: `com.android.tools:r8:9.5.34` from Google Maven, saved as
  `$SDKLENS_BENCH/tools/r8-9.5.34.jar`. Both D8 (no shrinking) and R8 come from this jar.

## Run

```sh
python build.py fetch            # ~310 MB of AAR/JAR files for the SDKs in sdks.toml
python build.py probe            # every init snippet should say "ok"
python build.py build --jobs 2   # ~180 APKs, a few hours on a laptop (R8 dominates)
python evaluate.py scan
python evaluate.py source
python evaluate.py exodus        # needs $SDKLENS_BENCH/exodus/trackers.json (see below)
python evaluate.py report        # results/tables.md, results/summary.json, results/rows.json
python ios_bundles.py
python fdroid_eval.py ~/sdklens-corpus
```

The `exodus` step compares sdklens with Exodus-style detection. Download Exodus Privacy's
public tracker list yourself, under its own licence, and save it as
`$SDKLENS_BENCH/exodus/trackers.json`. The bench reads its signatures at run time only. This
repository never stores or redistributes them.

`BENCH_JAVA_MEM` (default `3g`) and `BENCH_THREADS` (default `3`) bound D8/R8.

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
     `-overloadaggressively` (first 18 SDKs only; see docs/accuracy.md).
5. Add `lib/arm64-v8a/*.so` from the AARs (another ABI only when an AAR has no arm64-v8a),
   AAR `assets/`, and the Java resources of the jars (`META-INF/*.version`,
   `*.properties`, ...), as AGP would. `zipalign -P 16`, then `apksigner` with a throwaway key.

## The apps

- `single-<sdk>-<variant>`: one SDK. Variants plain and r8 for every SDK; r8agg for the first 18.
- `multiNN-<variant>`: 20 mixes of 3 to 6 SDKs drawn with `random.Random(2026)`, plus one
  non-tracker library each; plain and r8.
- `neg-*`: only non-tracker libraries (okhttp 4.12.0, Glide 5.0.10, AppCompat 1.8.0), plain and r8.
- `decoy-own-plain`: the app's own package is `com.example.sentrylike`, with app classes in
  `com.example.sentrylike.appsflyer`.
- `decoy-prefix-plain`: app classes in packages that share a *string* prefix but not a
  package prefix with registry SDKs (`io.sentryx.client`, `com.my.targeting.engine`,
  `com.qq.ex.widget`, ...). `decoy-prefix-sentry-plain` adds the real Sentry SDK to the same.

## Ground truth

`truth.json` has, per APK: the declared SDKs with the version actually resolved, how each was
called (`init`), the non-tracker libraries, the decoy packages, the whole resolved dependency
closure, and for R8 builds the share of classes R8 renamed (from its mapping file).

The evaluator counts, per APK:
- **declared** SDKs: must be found (a miss is a false negative);
- **transitive** SDKs: registry SDKs whose Maven coordinates are in the resolved closure but
  were not declared (for example `play-services-ads` brings `user-messaging-platform`). They
  are in the build, so finding them is correct, but R8 may legitimately remove them; they count
  neither as false positives nor as misses and are reported apart;
- anything else found is a **false positive**.

## Limits

- No real app code. A real app calls more of an SDK than one init call, and has its own
  manifest entries for SDKs (API keys in `<meta-data>`, for example `io.branch.sdk.BranchKey`
  or `com.google.android.gms.ads.APPLICATION_ID`). The synthetic apps do not add those keys,
  so after R8 they are a lower bound on what sdklens has to work with.
- Library Android resources are not compiled. Manifest attributes pointing at library
  resources are dropped, and no R classes are generated (R8 runs with `-ignorewarnings`).
- `resolve.py` reads POMs, not Gradle module metadata. Kotlin Multiplatform modules whose
  JVM jar is empty (okhttp 5) are not resolved to their Android variant.
- The manifest merger is not AGP's: no `tools:replace`/`tools:node` merge rules beyond
  `remove`, no placeholders other than `${applicationId}`.
- R8 is one version (9.5.34) with one set of default rules. Real builds vary.
- No ProGuard (pre-R8) builds, no DexGuard or commercial obfuscators, no string encryption,
  no packers.
- iOS: `ios_bundles.py` only places vendor dynamic frameworks in a `.app` folder. Nothing is
  linked, there is no main executable, and statically linked SDKs are not tested.
