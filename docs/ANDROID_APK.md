# PAMASMMA Prime for Android

## Packaging model
The Android package is a Capacitor shell that loads the existing production web app over HTTPS:
- Web: https://pamasmma-web-free.onrender.com
- API: https://pamasmma-api-free.onrender.com

It reuses the existing founder authentication, Gemini provider and MCP backend. No API keys or founder credentials are embedded in the APK. Packaging does not deploy or modify production and requires no paid Render resources.

## Build and install
1. Open the repository's GitHub Actions tab.
2. Run **Android APK** or use the successful workflow run triggered by a push/PR.
3. Download the `pamasmma-prime-android-debug` artifact.
4. Transfer `app-debug.apk` to Android and install it, allowing installs from the chosen file manager/browser if Android prompts.

The debug APK is for sideload testing, not a Play Store release. Public distribution requires a dedicated signing key stored only in GitHub Actions secrets and versioned release signing.

## Acceptance checks
- App launches on the production HTTPS origin.
- Founder sign-in and session restoration work.
- Gemini generation works through the existing API.
- MCP status is accurately reflected.
- OAuth return flows work in the app/browser.
- No secrets are bundled.
