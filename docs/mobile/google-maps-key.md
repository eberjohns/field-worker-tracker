# Google Maps key for the Android app

For the mobile team. This page covers how the worker app gets its Google Maps key, what it may and may not use, and what to check before a release. The same steps for the people who manage the Google Cloud project are in [runbook 08 §6](../runbooks/08-google-maps-keys.md). Drawing boundaries is covered in [handover-v2 §13](handover-v2.md#13-worksite-and-camp-boundaries-on-the-map), which also repeats this page for the mobile team (§14).

## Why the app needs a key
The app shows the worker's worksites and camp on a map with the **Maps SDK for Android**, drawing each boundary as a polygon. The SDK won't load map tiles without an API key. The key is used only for showing the map. Inside/outside checks run on the phone with the polygon itself, and the server checks every event again in PostGIS.

## Cost
- **No Map ID means no charge for map loads.** Without a Map ID (cloud-based styling), Google doesn't bill map loads from the Maps SDK for Android. Setting a Map ID moves the app onto a billed SKU, so the app must never set one.
- The project still has billing turned on (Google requires it), with the budget alert from runbook 08 §2.
- Pricing is Google's and can change. Whoever owns the project checks the Google Maps Platform pricing page once a year.

## Who does what

| Who | Does |
|---|---|
| **Client** | Owns the Google Cloud project and its billing account. |
| **Owner / our side** | Creates and restricts the Android key in the client's project. Sends it to the mobile team privately (never by email in plain text, never in a ticket or a repo). Sets the alerts. Rotates the key. |
| **Mobile team** | Sends us the package name and SHA-1 fingerprints. Wires the key in through a build variable. Tests debug and release builds. Never commits the key. |

## How the key is restricted
- **A separate key**, named `fwt-android-app`. It is never the web dashboard's browser key, and the app never gets that key.
- **Application restriction: Android apps.**
  - The package name with the **release SHA-1**: the **App signing key** certificate from Play Console → App integrity (when Play App Signing is on).
  - The **upload key SHA-1**, and the **debug SHA-1** (`./gradlew signingReport`) for testing. A separate test key (`fwt-android-test`) with the same restrictions works too.
- **API restriction: Maps SDK for Android only.**

## Putting the key in the app
The key goes into `AndroidManifest.xml` through the `MAPS_API_KEY` build variable, never as a literal:

```xml
<!-- AndroidManifest.xml, inside <application> -->
<meta-data
    android:name="com.google.android.geo.API_KEY"
    android:value="${MAPS_API_KEY}" />
```

```kotlin
// app/build.gradle.kts
android {
    defaultConfig {
        manifestPlaceholders["MAPS_API_KEY"] =
            (project.findProperty("MAPS_API_KEY") as String?)
                ?: System.getenv("MAPS_API_KEY")
                ?: ""
    }
}
```

- **Locally:** put `MAPS_API_KEY=...` in `~/.gradle/gradle.properties`, outside the repo.
- **CI:** store it as a `MAPS_API_KEY` secret, passed in as an environment variable.
- The Secrets Gradle Plugin with a git-ignored `secrets.properties` is fine as well.

## Rules
- **No Map ID.** Don't set `mapId` and don't use cloud-based styling. To style the map, use a local JSON style (`MapStyleOptions`).
- **No other Google APIs** with this key or from the app: no Places, Geocoding, Directions, Routes, Roads or Distance Matrix. The phone never geocodes or reverse-geocodes positions.
- **Coordinate order.** Boundaries arrive as GeoJSON, where each position is `[lng, lat]`. Build `LatLng(lat, lng)`, swapping the two. Drop the closing position, which repeats the first. Getting the order backwards puts Dubai sites in the Indian Ocean.
- **Don't commit or log the key.** Never write it in crash reports or analytics.

## What to send us
1. The **package name** (application id) for each build flavour that shows a map.
2. The **SHA-1 fingerprints:** the app signing key (from Play Console), the upload key and the debug key.
3. **Confirmation** that the key is read from `MAPS_API_KEY` and is not in the repository.
4. **The result of the release check** below, including the build number and phone model.

Send these to the owner. When the package name or a signing key changes, send them again, because the key's restriction must be updated first.

## Release checklist
- [ ] The release build reads `MAPS_API_KEY` from CI secrets, and the key isn't in the repo or the APK's source.
- [ ] The key's restriction lists this package name and the **App signing** SHA-1 (not only the upload key).
- [ ] On a real phone, the release build shows the map. Logcat has no `Authorization failure` or `API key not authorized`, which mean a wrong SHA-1 or package name.
- [ ] No `mapId` is set anywhere, and the map's style is a local JSON style or the default.
- [ ] The only Google API called is the Maps SDK for Android.
- [ ] Boundaries line up with the sites: a known site, such as one from the demo data, is drawn in the right place.
- [ ] A worksite with `boundary_missing: true` shows in the schedule with no polygon and no geofence.
