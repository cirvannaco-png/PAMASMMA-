# PAMASMMA Prime for Android

## Current packaging approach

The Android package is a Capacitor shell that opens the canonical production web application:

- Web application: https://pamasmma-web-free.onrender.com
- API: https://pamasmma-api-free.onrender.com

The app deliberately reuses the existing web frontend, founder authentication, Gemini provider and MCP backend. It does not embed API keys, founder credentials or other server secrets. No paid Render resources are required.

## Build an installable debug APK

1. Open GitHub Actions in the repository.
2. Run **Android APK** using workflow_dispatch, or push a change to the packaging branch.
3. Download the `pamasmma-prime-android-debug` artifact from the completed workflow run.
4. Transfer `app-debug.apk` to the Android device and install it. Android may ask you to allow installation from that file manager/browser.

The debug APK is signed with the Android debug signing key and is suitable for installation/testing. It is not the final Play Store or production release signing identity.

## Release hardening still required

Before public distribution, replace debug signing with a dedicated upload/release key stored only in GitHub Actions secrets, publish versioned signed APKs, and verify the official PAMASMMA launcher artwork. Never commit keystore files or passwords.

## Acceptance checks

- App launches and reaches the production origin over HTTPS.
- Founder sign-in and session restoration work.
- Gemini text generation works through the existing API.
- MCP integrations report their actual connected/pending/failed states.
- External OAuth flows can return to the browser/app correctly.
- No secrets are present in the APK.
- API and web deployments remain independently managed; APK packaging does not deploy or modify production.
