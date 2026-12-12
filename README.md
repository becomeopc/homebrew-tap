# BecomeOPC Homebrew tap

## Formulae

### Memvault

```sh
brew install becomeopc/tap/memvault
memvault version
```

Upgrade with `brew update && brew upgrade becomeopc/tap/memvault`.

### TrendPublish

```sh
brew install becomeopc/tap/trendpublish
trendpublish init && trendpublish daemon start
trendpublish open
```

Upgrade with `brew update && brew upgrade becomeopc/tap/trendpublish && trendpublish daemon restart`.

## Migrating from `liyown/tap`

This tap was transferred from `liyown/homebrew-tap` to `becomeopc/homebrew-tap`.
If you previously installed from `liyown/tap`, switch to the new tap:

```sh
brew untap liyown/tap
brew tap becomeopc/tap
brew install becomeopc/tap/memvault
```

## Automation

- `Formula/memvault.rb`: uses prebuilt archives and SHA-256 checksums from
  [liyown/memvault releases](https://github.com/liyown/memvault/releases), updated after each stable release.
- `Formula/trendpublish.rb`: installs [`@becomeopc/trendpublish`](https://www.npmjs.com/package/@becomeopc/trendpublish)
  with a pinned `node@24` runtime, updated by the [liyown/ai-trend-publish](https://github.com/liyown/ai-trend-publish)
  release workflow.
