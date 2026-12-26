# Releasing

Releases are published to PyPI as `allrgb-foundhidden` through PyPI Trusted
Publishing (GitHub OIDC). No PyPI token or repository secret is stored in this
repository.

## One-time PyPI setup

You need a free [PyPI](https://pypi.org/account/register/) account with 2FA
enabled and admin access to the `Korotomx/foundhidden` GitHub repository.

1. Sign in to PyPI and enable two-factor authentication.
2. Open **Publishing** on your PyPI account
   (<https://pypi.org/manage/account/publishing/>).
3. Add a **pending publisher** with these exact values:
   - **PyPI Project Name:** `allrgb-foundhidden`
   - **Owner:** `Korotomx`
   - **Repository name:** `foundhidden`
   - **Workflow name:** `publish.yml`
   - **Environment name:** `pypi`
4. Save. The first successful workflow run turns the pending publisher into a
   normal trusted publisher for the project.

The values must match `.github/workflows/publish.yml`; a mismatch produces an
`invalid-publisher` error during upload.

## Release checklist

1. Update the version in `pyproject.toml` and `allrgb/__init__.py`, the README
   badge/version text, `scripts/check_dist.py`, and the version assertions in
   the test suite. Add a `CHANGELOG.md` section for the version.
2. Run the local checks:

   ```bash
   python -m unittest discover -s tests -v
   ruff check allrgb tests scripts
   python -m build
   python scripts/check_dist.py dist
   ```

3. Commit the release prep and create/push a tag matching the version exactly,
   for example `v3.1.0`:

   ```bash
   git tag v3.1.0
   git push origin v3.1.0
   ```

4. Publish with either path:
   - **GitHub Release:** draft a release for the tag and publish it. The
     `publish` workflow runs on `release: published`.
   - **Manual run:** GitHub → **Actions** → **publish** → **Run workflow**, enter
     the existing tag (for example `v3.1.0`).

   The workflow checks that the tag matches `pyproject.toml`, runs the test
   suite, builds wheel and sdist, runs `scripts/check_dist.py`, then uploads to
   PyPI. If the tag and version disagree, the run fails before publishing.

5. Verify the release:

   ```bash
   uvx --from "allrgb-foundhidden[web,ffmpeg]" foundhidden-web --open
   uvx --from "allrgb-foundhidden[web,ffmpeg]" foundhidden --help
   ```

   Check `https://pypi.org/project/allrgb-foundhidden/` for the new version,
   the wheel/sdist artifacts, and that the launched UI's `/api/info` reports
   the released version.

## Manual fallback

If GitHub Actions or Trusted Publishing is unavailable, a maintainer can build
and upload locally with a project-scoped PyPI API token:

```bash
python -m build
python scripts/check_dist.py dist
uv publish --token "$PYPI_API_TOKEN"
# or: twine upload dist/*
```

Create the token under PyPI **Account settings → API tokens**. For the very
first release — before `allrgb-foundhidden` exists on PyPI — only an
account-scoped token is available; after the first successful Trusted
Publishing release, create a project-scoped token limited to
`allrgb-foundhidden`. Never commit a token or paste it into the repository,
chat, issues, or logs. PyPI versions are immutable: if a version already
exists, bump the version and tag instead of retrying the same one.

## Troubleshooting

- **`invalid-publisher`:** the pending/trusted publisher fields do not match
  the repository, workflow filename, environment name, or owner.
- **Tag/version mismatch:** the checked-out tag must be `v` + the version in
  `pyproject.toml` (for example `v3.1.0` for `3.1.0`).
- **Missing `id-token: write`:** the job needs the `id-token: write` permission
  and the `pypi` environment shown in the workflow.
- **Tests fail before upload:** fix the branch/tag and publish a new tag; no
  artifacts are uploaded when an earlier step fails.
