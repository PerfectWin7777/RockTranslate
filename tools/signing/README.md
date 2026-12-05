# Windows code signing (SignPath Foundation)

The release workflow signs `RockTranslate.exe` and the installer through
[SignPath](https://about.signpath.io/product/open-source) once the project is
accepted by SignPath Foundation. Until the variables below exist, the workflow
builds and publishes unsigned files exactly as before.

## One-time setup (after acceptance)

1. In SignPath, create the project **`rocktranslate`**, linked to this GitHub
   repository as its trusted build system (GitHub Actions).
2. Add two **artifact configurations** with these slugs and contents:
   - `app` → [`artifact-configuration-app.xml`](artifact-configuration-app.xml)
   - `installer` → [`artifact-configuration-installer.xml`](artifact-configuration-installer.xml)
3. Use the signing policy given by SignPath Foundation (normally
   `release-signing`, with manual approval).
4. In GitHub → *Settings → Secrets and variables → Actions*:
   - secret **`SIGNPATH_API_TOKEN`**: a CI user token from SignPath;
   - variable **`SIGNPATH_ORGANIZATION_ID`**: your SignPath organization id;
   - optional variables `SIGNPATH_PROJECT_SLUG` (default `rocktranslate`)
     and `SIGNPATH_SIGNING_POLICY_SLUG` (default `release-signing`).

Signing runs only on the `main` branch (published releases). Each request
waits for your approval in SignPath (the workflow waits up to 1 hour per file).
