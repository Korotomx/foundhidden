# Issue tracker

The public tracker is GitHub Issues:

<https://github.com/Korotomx/foundhidden/issues>

The repository is renamed from `reforming` to `foundhidden`; GitHub redirects
old links. Until the owner completes that rename, use the new URL in new
content and keep old links as historical references.

## Local source of truth

The vault remains the source of the code. Local specs and tickets live in the
vault under `.scratch/foundhidden-v3/`; they are planning artifacts and are not
part of the published mirror:

- `spec.md` — the approved 3.0.0 specification
- `issues/NN-*.md` — tracer-bullet tickets with blockers and acceptance checks

Each ticket becomes one public issue when it is worked on. One issue per
vertical slice; one commit per completed ticket on `main`. External PRs are
brought back as patches to the vault.

## Labels

Use these labels when the repository settings allow them:

- `ready-for-agent` — scoped, has acceptance checks, and can be started
- `bug`
- `feature`
- `docs`
- `performance`
- `blocked` — waiting on another issue or an external prerequisite

## Templates

- Bug report: `.github/ISSUE_TEMPLATE/bug_report.md`
- Feature request: `.github/ISSUE_TEMPLATE/feature_request.md`

## Triage flow

1. Check the local spec and existing tickets before opening a duplicate.
2. Link blocking issues in the issue body.
3. Keep the acceptance checks observable from the outside (commands, HTTP
   responses, packaged assets, migration behaviour).
4. Close an issue with the commit or PR that proves the checks.
5. Do not rewrite historical raw material or the source video's title.
