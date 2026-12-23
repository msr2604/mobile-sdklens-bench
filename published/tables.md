sdklens 0.1.1, registry 2026.12.22 (sha256:c1b2fa0874fd988d8c1d0ed8b7c0cc58af16e263e0c6bbf94dc8a3c386306195); 177 apps built, 177 scanned.

### Overall (declared SDKs)

| apps | variant | APKs | TP | FN | FP | precision [95% CI] | recall [95% CI] |
|---|---|---|---|---|---|---|---|
| single | plain | 54 | 54 | 0 | 0 | 54/54 = 1.000 [0.93, 1.00] | 54/54 = 1.000 [0.93, 1.00] |
| single | r8 | 54 | 51 | 3 | 0 | 51/51 = 1.000 [0.93, 1.00] | 51/54 = 0.944 [0.85, 0.98] |
| single | r8agg | 18 | 17 | 1 | 0 | 17/17 = 1.000 [0.82, 1.00] | 17/18 = 0.944 [0.74, 0.99] |
| single | all | 126 | 122 | 4 | 0 | 122/122 = 1.000 [0.97, 1.00] | 122/126 = 0.968 [0.92, 0.99] |
| multi | plain | 20 | 94 | 0 | 0 | 94/94 = 1.000 [0.96, 1.00] | 94/94 = 1.000 [0.96, 1.00] |
| multi | r8 | 20 | 88 | 6 | 0 | 88/88 = 1.000 [0.96, 1.00] | 88/94 = 0.936 [0.87, 0.97] |
| multi | all | 40 | 182 | 6 | 0 | 182/182 = 1.000 [0.98, 1.00] | 182/188 = 0.968 [0.93, 0.99] |
| all | plain | 74 | 148 | 0 | 0 | 148/148 = 1.000 [0.97, 1.00] | 148/148 = 1.000 [0.97, 1.00] |
| all | r8 | 74 | 139 | 9 | 0 | 139/139 = 1.000 [0.97, 1.00] | 139/148 = 0.939 [0.89, 0.97] |
| all | r8agg | 18 | 17 | 1 | 0 | 17/17 = 1.000 [0.82, 1.00] | 17/18 = 0.944 [0.74, 0.99] |
| all | all | 166 | 304 | 10 | 0 | 304/304 = 1.000 [0.99, 1.00] | 304/314 = 0.968 [0.94, 0.98] |

### Recall when LOW findings are hidden (`--min-confidence medium`)

| variant | recall at MEDIUM+ |
|---|---|
| plain | 148/148 = 1.000 [0.97, 1.00] |
| r8 | 139/148 = 0.939 [0.89, 0.97] |
| r8agg | 17/18 = 0.944 [0.74, 0.99] |

### Precision by reported confidence level (all findings in SDK apps)

| level | findings | precision [95% CI] | by variant |
|---|---|---|---|
| HIGH | 0 | n/a |  |
| MEDIUM | 430 | 430/430 = 1.000 [0.99, 1.00] | plain 208, r8 194, r8agg 28 |
| LOW | 0 | n/a |  |

30 of these findings name an SDK that is only there as a copy inside another SDK (in_build.toml, rows with `package`).

### Recall after R8, by SDK and by renamed classes

| after R8 | found |
|---|---|
| SDKs found in at least one R8 app | 51/54 = 0.944 [0.85, 0.98] |
| SDKs found in every R8 app | 50/54 = 0.926 [0.82, 0.97] |
| declared SDKs, 0% to under 50% of classes renamed | 65/68 |
| declared SDKs, 50% to under 80% of classes renamed | 40/42 |
| declared SDKs, 80% to under 90% of classes renamed | 11/11 |
| declared SDKs, 90% or more of classes renamed | 40/45 |

### SDKs pulled in transitively (in the build, not declared)

| SDK | variant | found / in build |
|---|---|---|
| firebase_messaging | plain | 2/2 |
| firebase_messaging | r8 | 2/2 |
| firebase_messaging | r8agg | 1/1 |
| google_ads_identifier | plain | 22/22 |
| google_ads_identifier | r8 | 22/22 |
| google_ads_identifier | r8agg | 4/4 |
| google_sign_in | plain | 3/3 |
| google_sign_in | r8 | 3/3 |
| google_ump | plain | 3/3 |
| google_ump | r8 | 3/3 |
| google_ump | r8agg | 1/1 |
| iab_open_measurement | plain | 19/19 |
| iab_open_measurement | r8 | 15/19 |
| iab_open_measurement | r8agg | 2/3 |
| mytracker | plain | 2/2 |
| mytracker | r8 | 2/2 |
| play_integrity | plain | 3/3 |
| play_integrity | r8 | 3/3 |
| play_integrity | r8agg | 1/1 |
| tiktok_business_sdk | plain | 2/2 |
| tiktok_business_sdk | r8 | 2/2 |
| yandex_appmetrica | plain | 1/1 |
| yandex_appmetrica | r8 | 1/1 |
| yandex_appmetrica | r8agg | 1/1 |
| yandex_varioqub | plain | 2/2 |
| yandex_varioqub | r8 | 2/2 |
| yandex_varioqub | r8agg | 1/1 |

### Per SDK (single-SDK and multi-SDK apps; found / built)

| SDK | plain | R8 | R8 aggressive | evidence kinds left after R8 | version exact | init |
|---|---|---|---|---|---|---|
| adjust | 1/1 (M1) | 1/1 (M1) | 1/1 (M1) | class_prefix, manifest_component | 0/3, 3 none | snippet |
| airship | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component, meta_data | 0/6, 6 none | snippet |
| alipay_sdk | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix, manifest_component | 0/4, 4 none | snippet |
| amplitude | 1/1 (M1) | 1/1 (M1) | 1/1 (M1) | class_prefix | 0/3, 3 none | snippet |
| applovin | 4/4 (M4) | 4/4 (M4) | 1/1 (M1) | class_prefix, manifest_component, native_lib | 0/9, 9 none | snippet |
| appsflyer | 3/3 (M3) | 3/3 (M3) | 1/1 (M1) | class_prefix | 0/7, 7 none | snippet |
| baidu_location | 3/3 (M3) | 3/3 (M3) | 0/0 | native_lib | 0/6, 6 none | snippet |
| branch | 4/4 (M4) | 0/4 | 0/1 | - | 0/4, 4 none | snippet |
| braze | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component | 0/6, 6 none | snippet |
| bugsnag | 2/2 (M2) | 2/2 (M2) | 1/1 (M1) | class_prefix, manifest_component, native_lib | 0/5, 5 none | snippet |
| bytedance_applog | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component, meta_data | 0/6, 6 none | snippet |
| chartboost | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component | 0/6, 6 none | snippet |
| clevertap | 6/6 (M6) | 6/6 (M6) | 0/0 | class_prefix, manifest_component | 0/12, 12 none | snippet |
| countly | 4/4 (M4) | 4/4 (M4) | 0/0 | class_prefix, manifest_component | 0/8, 8 none | snippet |
| datadog_rum | 4/4 (M4) | 4/4 (M4) | 1/1 (M1) | class_prefix, manifest_component | 0/9, 9 none | snippet |
| digital_turbine_fyber | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component, maven_artifact | 0/6, 6 none | snippet |
| facebook_sdk | 1/1 (M1) | 1/1 (M1) | 1/1 (M1) | manifest_component | 0/3, 3 none | snippet |
| firebase_analytics | 2/2 (M2) | 2/2 (M2) | 1/1 (M1) | manifest_component, meta_data, version_file | 5/5 | snippet |
| firebase_crashlytics | 1/1 (M1) | 1/1 (M1) | 1/1 (M1) | class_prefix, meta_data | 0/3, 3 none | snippet |
| flurry | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component | 0/6, 6 none | snippet |
| gaode_amap_location | 2/2 (M2) | 0/2 | 0/0 | - | 0/2, 2 none | snippet |
| getui | 5/5 (M5) | 5/5 (M5) | 0/0 | class_prefix, manifest_component, meta_data | 0/10, 10 none | snippet |
| google_mobile_ads | 3/3 (M3) | 3/3 (M3) | 1/1 (M1) | class_prefix, manifest_component, meta_data, version_file | 7/7 | snippet |
| google_ump | 2/2 (M2) | 2/2 (M2) | 1/1 (M1) | version_file | 5/5 | snippet |
| heap | 1/1 (M1) | 1/1 (M1) | 0/0 | class_prefix, manifest_component | 0/2, 2 none | snippet |
| huawei_hms_core | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix, manifest_component, meta_data | 0/4, 4 none | snippet |
| inmobi | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component | 0/6, 6 none | snippet |
| instabug | 6/6 (M6) | 6/6 (M6) | 0/0 | class_prefix, manifest_component | 0/12, 12 none | snippet |
| ironsource | 3/3 (M3) | 3/3 (M3) | 1/1 (M1) | class_prefix, manifest_component, maven_artifact | 0/7, 7 none | snippet |
| jpush | 4/4 (M4) | 4/4 (M4) | 0/0 | class_prefix, manifest_component | 0/8, 8 none | snippet |
| kochava | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix | 0/4, 4 none | snippet |
| liftoff_vungle | 4/4 (M4) | 4/4 (M4) | 0/0 | class_prefix, manifest_component | 0/8, 8 none | snippet |
| microsoft_app_center | 5/5 (M5) | 5/5 (M5) | 0/0 | class_prefix | 0/10, 10 none | snippet |
| microsoft_clarity | 4/4 (M4) | 4/4 (M4) | 0/0 | class_prefix, manifest_component | 0/8, 8 none | snippet |
| mintegral | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix, manifest_component | 0/4, 4 none | snippet |
| mixpanel | 2/2 (M2) | 1/2 (M1) | 1/1 (M1) | class_prefix | 0/4, 4 none | snippet |
| mytarget | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix, manifest_component | 0/4, 4 none | snippet |
| mytracker | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix | 0/6, 6 none | snippet |
| new_relic | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component | 0/6, 6 none | snippet |
| onesignal | 2/2 (M2) | 2/2 (M2) | 1/1 (M1) | class_prefix, manifest_component, meta_data | 0/5, 5 none | snippet |
| pangle | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix, manifest_component, maven_artifact | 0/4, 4 none | snippet |
| posthog | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix, maven_artifact | 0/4, 4 none | snippet |
| pushwoosh | 4/4 (M4) | 4/4 (M4) | 0/0 | class_prefix, manifest_component | 0/8, 8 none | snippet |
| revenuecat | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix, manifest_component, meta_data | 0/4, 4 none | snippet |
| sensors_data | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component, meta_data | 0/6, 6 none | snippet |
| sentry | 2/2 (M2) | 1/1 (M1) | 1/1 (M1) | class_prefix, manifest_component, maven_artifact, native_lib | 0/4, 4 none | snippet |
| tencent_bugly | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix, native_lib | 0/4, 4 none | snippet |
| tencent_gdt | 3/3 (M3) | 3/3 (M3) | 0/0 | class_prefix, manifest_component | 0/6, 6 none | snippet |
| umeng | 2/2 (M2) | 0/2 | 0/0 | - | 0/2, 2 none | snippet |
| unity_ads | 1/1 (M1) | 1/1 (M1) | 1/1 (M1) | class_prefix, manifest_component, meta_data | 0/3, 3 none | snippet |
| vk_sdk | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix, manifest_component | 0/4, 4 none | snippet |
| wechat_open_sdk | 2/2 (M2) | 2/2 (M2) | 0/0 | class_prefix | 0/4, 4 none | snippet |
| yandex_appmetrica | 4/4 (M4) | 4/4 (M4) | 0/0 | class_prefix, manifest_component, maven_artifact | 0/8, 8 none | snippet |
| yandex_mobile_ads | 2/2 (M2) | 2/2 (M2) | 1/1 (M1) | class_prefix, manifest_component, maven_artifact | 0/5, 5 none | snippet |

### Version detection (declared SDKs that were found)

| outcome | count |
|---|---|
| exact | 17/305 = 0.056 [0.04, 0.09] |
| none reported | 288 |
| different | 0 |

### Findings for SDKs not in the build (false positives)

| APK | SDK | confidence | evidence |
|---|---|---|---|

### Missed declared SDKs

| APK | SDK | init | renamed % |
|---|---|---|---|
| multi01-r8 | branch | snippet | 95.1 |
| multi02-r8 | gaode_amap_location | snippet | 36.1 |
| multi12-r8 | umeng | snippet | 64.3 |
| multi13-r8 | branch | snippet | 41.8 |
| multi16-r8 | branch | snippet | 51.7 |
| multi19-r8 | mixpanel | snippet | 12.7 |
| single-branch-r8 | branch | snippet | 92.1 |
| single-branch-r8agg | branch | snippet | 92.1 |
| single-gaode_amap_location-r8 | gaode_amap_location | snippet | 98.8 |
| single-umeng-r8 | umeng | snippet | 99.6 |

### Negative and decoy apps

| APK | libraries | declared SDKs | decoy packages | findings |
|---|---|---|---|---|
| decoy-own-plain | okhttp | - | 2 | none |
| decoy-prefix-plain | okhttp | - | 12 | none |
| decoy-prefix-sentry-plain | - | sentry | 12 | sentry (medium) |
| neg-appcompat-plain | appcompat | - | 0 | none |
| neg-appcompat-r8 | appcompat | - | 0 | none |
| neg-glide-plain | glide | - | 0 | none |
| neg-glide-r8 | glide | - | 0 | none |
| neg-libs-plain | okhttp, glide, appcompat | - | 0 | none |
| neg-libs-r8 | okhttp, glide, appcompat | - | 0 | none |
| neg-okhttp-plain | okhttp | - | 0 | none |
| neg-okhttp-r8 | okhttp | - | 0 | none |

### Binary + synthetic gradle.lockfile (single-SDK apps)

| variant | declared SDKs | HIGH | MEDIUM | LOW | only in source (not seen in the APK) | missed |
|---|---|---|---|---|---|---|
| plain | 54 | 54 | 0 | 0 | 0 | 0 |
| r8 | 54 | 51 | 0 | 0 | 3 | 0 |

### Exodus-style class-signature detection on the same APKs

| SDKs | variant | declared SDKs with an Exodus tracker | sdklens recall | Exodus-style recall |
|---|---|---|---|---|
| all | plain | 119 | 119/119 = 1.000 [0.97, 1.00] | 106/119 = 0.891 [0.82, 0.94] |
| all | r8 | 119 | 110/119 = 0.924 [0.86, 0.96] | 93/119 = 0.782 [0.70, 0.85] |
| all | r8agg | 16 | 15/16 = 0.938 [0.72, 0.99] | 14/16 = 0.875 [0.64, 0.97] |
| without old signatures | plain | 106 | 106/106 = 1.000 [0.97, 1.00] | 106/106 = 1.000 [0.97, 1.00] |
| without old signatures | r8 | 106 | 97/106 = 0.915 [0.85, 0.95] | 93/106 = 0.877 [0.80, 0.93] |
| without old signatures | r8agg | 16 | 15/16 = 0.938 [0.72, 0.99] | 14/16 = 0.875 [0.64, 0.97] |

Old signatures: the Exodus list names older packages for braze, kochava, liftoff_vungle, yandex_appmetrica than the versions built here use. Not compared, no tracker in the list: alipay_sdk, bytedance_applog, datadog_rum, getui, google_ump, microsoft_clarity, posthog, revenuecat, tencent_gdt, wechat_open_sdk.

Exodus-style trackers named in single-SDK apps that are not the SDK in the build (APKs, all variants):

| SDK built | Exodus tracker reported | APKs |
|---|---|---|
| bytedance_applog | Pangle | 2 |
| google_mobile_ads | Google Firebase Analytics | 1 |
| yandex_mobile_ads | AppMonet | 3 |

Exodus-style hits on negative/decoy apps: decoy-prefix-plain: Adjust, AppLovin (MAX and SparkLabs), AppsFlyer, Bugsnag, Flurry, MixPanel, OneSignal, Sentry, myTarget, decoy-prefix-sentry-plain: Adjust, AppLovin (MAX and SparkLabs), AppsFlyer, Bugsnag, Flurry, MixPanel, OneSignal, Sentry, myTarget
