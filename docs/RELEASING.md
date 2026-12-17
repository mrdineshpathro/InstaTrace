# Releasing InstaTrace

Releases are built from an authorized `v<semver>` tag, signed offline and validated before upload.

## Prerequisites

- Push access to `mrdineshpathro/InstaTrace`.
- Python 3.10+ with `pip install -r requirements-dev.txt`.
- The Ed25519 signing key, stored outside the repository. Never commit it or paste it into chat/issues.
- Repository secret `RELEASE_SIGNING_KEY` containing the private key PEM. Without it the release workflow fails at “Sign SHA256SUMS”.
- The public key and key id pinned in `updater/verifier.py`.

## Prepare

1. Update `VERSION` (single source of truth).
2. Add `docs/releases/v<version>.md`.
3. Add a matching `## [<version>]` section to `CHANGELOG.md`.
4. Run:

```bash
python scripts/version_check.py
python scripts/version_check.py --tag v<version>
ruff check .
pytest -q
```

`instatrace.__version__`, `updater.__version__`, `VERSION` and the tag must agree.

## Build and sign

```bash
python scripts/build_release.py --version <version>
UPDATE_SIGNING_KEY="$(cat /path/to/update-signing-key.pem)" \
  python scripts/sign_release.py \
  --sums dist/release/SHA256SUMS \
  --output dist/release/SHA256SUMS.sig
python scripts/validate_release.py --version <version> --target tar.gz
python scripts/validate_release.py --version <version> --target zip
```

The build produces:

```text
dist/release/
├── instatrace-v<version>.tar.gz
├── instatrace-v<version>.zip
├── release-manifest.json
├── SHA256SUMS
└── SHA256SUMS.sig
```

The manifest includes only archive checksums and installer metadata. It deliberately has no database schema field in v8.

## Publish

Create and push the tag, then publish the GitHub release with all five assets. In CI this is handled by `.github/workflows/release.yml`; the job verifies the tag, builds, signs and uploads.

```bash
git tag -a v<version> -m "InstaTrace v<version>"
git push origin v<version>
```

If the signing secret is missing, the workflow stops before uploading. Set it from an authorized machine:

```bash
gh secret set RELEASE_SIGNING_KEY < /path/to/update-signing-key.pem
```

Never place the private key in the repository, an artifact, a log or a release note.

## Post-release checks

```bash
gh release view v<version> --json assets
python scripts/validate_release.py --dir dist/release --version <version>
```

Verify the release contains both archives, the manifest and the signature, then test `[11]`/`[12]` from a clean v8 installation.
