# BecomeOPC Homebrew tap

Install Memvault on macOS or Linux:

```sh
brew install becomeopc/tap/memvault
memvault version
```

Upgrade with `brew update && brew upgrade becomeopc/tap/memvault`.

## Migrating from `liyown/tap`

This tap was transferred from `liyown/homebrew-tap` to `becomeopc/homebrew-tap`.
If you previously installed from `liyown/tap`, switch to the new tap:

```sh
brew untap liyown/tap
brew tap becomeopc/tap
brew install becomeopc/tap/memvault
```

Formulae use the prebuilt archives and SHA-256 checksums from
[liyown/memvault releases](https://github.com/liyown/memvault/releases).
The Memvault Release workflow updates `Formula/memvault.rb` after each stable
release using a deploy key scoped to this repository.
