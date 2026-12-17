# Releasing InstaTrace

Releases are built from authorized version tags only. Every published release
must be signed, reproducible from the tagged tree and validated before upload.

## Prerequisites

- Push access to the repository and a tag that matches `v<semver>` exactly.
- Python 3.10+ with project requirements: `pip install -e .[dev]` plus
  `cryptography>=42`.
- The offline Ed25519 signing key, stored outside the repository. Never commit
  the private key or paste it into an issue, PR or chat.

Generate a publisher key once:

```bash
openssl genpkey -algorithm ED25519 -out ~/.config/instatrace/update-signing-key.pem
chmod 600 ~/.config/instatrace/update-signing-key.pem
python scripts/sign_release.py --print-public-key \
  --key "$(cat ~/.config/instatrace/update-signing-key.pem)"
```

Record the printed public key and key id in `updater/verifier.py`
(`DEFAULT_PUBLIC_KEY`, `DEFAULT_KEY_ID`). Keep an offline backup of the private
key; losing it means existing installations cannot verify future releases.

## 1. Prepare the tree

1. Update `VERSION` (single source of truth) and `instatrace/__init__.py` reads
   it automatically.
2. Add `docs/releases/v<version>.md`.
3. Add a matching `CHANGELOG.md` section and date.
4. Confirm versions agree:

```bash
python scripts/version_check.py
python -c "import instatrace, updater; print(instatrace.__version__, updater.__version__)"
```

All three must be identical. The build refuses to run otherwise.

## 2. Test

```bash
python -m pytest
ruff check .
node --check instatrace/web/static/app.js
python -m build
```

## 3. Build deterministic packages

```bash
python scripts/build_release.py --version "$(cat VERSION)"
```

Output in `dist/release/`:

```
instatrace-v<version>.tar.gz
instatrace-v<version>.zip
release-manifest.json
SHA256SUMS
release-notes.md
```

The builder uses `SOURCE_DATE_EPOCH` (or the tag/git timestamp) for archive
metadata so the same tree produces the same bytes. It never includes `.git`,
`.venv`, `node_modules`, databases, results, backups, update state or key
material.

## 4. Sign the checksums

```bash
export UPDATE_SIGNING_KEY="$(cat ~/.config/instatrace/update-signing-key.pem)"
python scripts/sign_release.py \
  --sums dist/release/SHA256SUMS \
  --output dist/release/SHA256SUMS.sig
unset UPDATE_SIGNING_KEY
```

`UPDATE_SIGNING_KEY` may be a PEM private key or a base64-encoded 32-byte
Ed25519 seed. `SHA256SUMS.sig` is a base64 detached signature over the exact
bytes of `SHA256SUMS`. Never place the key in a file inside the repository or in
a shell history line that is committed.

## 5. Validate the release exactly as an installer sees it

```bash
python scripts/validate_release.py --version "$(cat VERSION)"
```

This verifies the signature and checksum, checks the manifest version/assets,
extracts the archive with the production path-traversal rules and confirms the
version inside the package.

## 6. Publish

```bash
git tag -s "v$(cat VERSION)" -m "InstaTrace v$(cat VERSION)"
git push origin "v$(cat VERSION)"
gh release create "v$(cat VERSION)" \
  --title "InstaTrace v$(cat VERSION)" \
  --notes-file "docs/releases/v$(cat VERSION).md" \
  dist/release/instatrace-v*.tar.gz \
  dist/release/instatrace-v*.zip \
  dist/release/SHA256SUMS \
  dist/release/SHA256SUMS.sig \
  dist/release/release-manifest.json
```

Only tags reachable from `main` and matching the release workflow's `v*` filter
are authorized. The workflow:

1. runs the full test suite, `ruff` and version validation;
2. builds the packages, checksums and manifest;
3. signs `SHA256SUMS` when the `RELEASE_SIGNING_KEY` secret is configured;
4. validates the resulting assets;
5. creates the GitHub release with generated notes and uploads assets;
6. uses least-privilege `GITHUB_TOKEN` permissions (`contents: write` only on
   the release job).

If `RELEASE_SIGNING_KEY` is absent, the workflow stops before publishing an
unsigned release. Configure it as a repository secret containing the PEM or
base64 seed; rotate it only with a documented transition, because older clients
trust the embedded public key.

## 7. Post-release verification

On a test machine:

```bash
pip install --upgrade https://github.com/<owner>/<repo>/releases/download/v<version>/instatrace-v<version>.tar.gz
instatrace --version
instatrace update --check
```

A fresh installation of the previous version must see the new release, download
and verify it, install it and expose it after restart. Roll back once with
`instatrace update --rollback` and confirm the previous version runs.

## Beta releases

Mark prereleases on GitHub (`--prerelease`) and use a semver suffix such as
`v7.1.0-beta.1`. Stable clients ignore them; users opt in with
`instatrace update --channel beta` or the dashboard channel selector.

## Checklist

- [ ] `VERSION`, CHANGELOG, release notes and runtime versions agree
- [ ] tests and lint pass with no skipped updater security tests
- [ ] deterministic archives built from a clean tree
- [ ] `SHA256SUMS`, `SHA256SUMS.sig` and `release-manifest.json` present
- [ ] signature made with the publisher key and verified locally
- [ ] tag is `v<semver>` on `main`
- [ ] no secrets, keys, databases, results or backups in the archives
- [ ] installation, upgrade, restart and rollback tested
