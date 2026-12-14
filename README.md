# BecomeOPC Homebrew tap

## Formulae

### img

```sh
brew install becomeopc/tap/img
img version
```

Upgrade with `brew update && brew upgrade becomeopc/tap/img`.

> Note: `becomeopc/tap` provides both the `img` CLI formula and the `img` desktop cask. Use `--cask` to install the desktop app.

### TrendPublish

```sh
brew install becomeopc/tap/trendpublish
trendpublish init && trendpublish daemon start
trendpublish open
```

Upgrade with `brew update && brew upgrade becomeopc/tap/trendpublish && trendpublish daemon restart`.

### Memvault

```sh
brew install becomeopc/tap/memvault
memvault version
```

Upgrade with `brew update && brew upgrade becomeopc/tap/memvault`.

## Casks

Desktop casks declare `auto_updates true`: Homebrew manages initial installation, while subsequent updates are handled by each app's built-in updater.

### Shima

```sh
brew install --cask becomeopc/tap/shima
```

### img (Desktop)

```sh
brew install --cask becomeopc/tap/img
```

## Migrating from `liyown/tap`

This tap was transferred from `liyown/homebrew-tap` to `becomeopc/homebrew-tap`.
If you previously installed from `liyown/tap`, switch to the new tap:

```sh
brew untap liyown/tap
brew tap becomeopc/tap
brew install becomeopc/tap/memvault
```

## Automation

Formulae and casks are kept up to date by this repository's self-update workflows using only the built-in `GITHUB_TOKEN` (no cross-repo PATs or deploy keys):

- `.github/workflows/update-formulae.yml`: runs every 6 hours (and via `workflow_dispatch`) to sync formulae and casks from upstream release metadata and commit only when changed.
  - BecomeOPC Release Registry products (`Formula/img.rb`, `Formula/trendpublish.rb`, `Casks/img.rb`, `Casks/shima.rb`) query `GET https://becomeopc.com/api/v1/releases/public/products/<slug>/latest` (`stable` channel) first and fall back to `?channel=next` only on HTTP 404, emitting version-pinned `https://becomeopc.com/dl/<slug>/v<version>/<filename>` URLs (HTTP 302 to immutable R2 CDN objects for download counting with identical SHA-256):
    - `Formula/img.rb`: reads `/products/img/latest` (CLI tarballs and platform SHA-256 digests).
    - `Formula/trendpublish.rb`: reads `/products/trendpublish/latest` (`stable` preferred; falls back to `?channel=next` while no `stable` release is published).
    - `Casks/img.rb`: reads `/products/img/latest` (macOS desktop `.zip` preferred over `.dmg` for `arm64`/`x86_64`).
    - `Casks/shima.rb`: reads `/products/shima/latest` (macOS universal `.zip` preferred over `.dmg`).
  - `Formula/memvault.rb`: reads `GET https://api.github.com/repos/liyown/memvault/releases/latest` (per-asset SHA-256 `digest` with `SHA256SUMS` fallback).
  - Products with no published upstream release (HTTP 404 on both `stable` and `next`, or 404 on GitHub Releases) are skipped cleanly without modifying existing formulae/casks or generating placeholders.
- `.github/workflows/check-drift.yml`: runs daily (read-only) with `python3 scripts/sync_formulae.py --check` and fails if any published formula or cask has drifted from upstream metadata.
- `.github/workflows/ci.yml`: runs on pull requests and `main` pushes to verify unit tests, Ruby syntax, and dry-run sync.

### Local testing

```sh
python3 -m unittest discover -s tests -v
python3 scripts/sync_formulae.py --dry-run
python3 scripts/sync_formulae.py --check
```
