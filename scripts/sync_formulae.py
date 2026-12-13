#!/usr/bin/env python3
"""Synchronize and drift-check BecomeOPC Homebrew formulae from release metadata.

Sources:
- `img`: BecomeOPC public release API (`GET /products/img/latest`, stable channel).
- `trendpublish`: BecomeOPC public release API (`GET /products/trendpublish/latest?channel=next`,
  falling back to `GET /products/trendpublish/latest` ONLY on HTTP 404).
- `memvault`: GitHub Releases API (`GET /repos/liyown/memvault/releases/latest`), using
  per-asset `digest` with `SHA256SUMS` fallback (zero cross-repo deploy keys).

Behavior when upstream has no published release (HTTP 404):
- Skips the product cleanly, preserves any existing formula untouched, never writes a
  placeholder or broken formula, logs the skip reason, and does not fail the run.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

DEFAULT_API_BASE = "https://becomeopc.com/api/v1/releases/public"
DEFAULT_GITHUB_API_BASE = "https://api.github.com"
DEFAULT_MEMVAULT_REPO = "liyown/memvault"
ALL_PRODUCTS = ("img", "trendpublish", "memvault")

PLATFORM_CDN_ALLOWED_HOSTS = frozenset({"downloads.becomeopc.com"})
GITHUB_RELEASE_ALLOWED_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
UNSAFE_RUBY_CHARS = ('"', "\\", "\n", "\r", "#{", "#@", "#$")

IMG_NON_CLI_EXTS = (
    ".dmg",
    ".pkg",
    ".exe",
    ".msi",
    ".msix",
    ".msixbundle",
    ".deb",
    ".rpm",
    ".appimage",
    ".sha256",
    ".sha512",
    ".sig",
    ".asc",
    ".txt",
    ".json",
    ".appinstaller",
)

TRENDPUBLISH_EXCLUDED_EXTS = (
    ".zip",
    ".sha256",
    ".sha512",
    ".sig",
    ".asc",
    ".txt",
    ".json",
)


class SyncError(RuntimeError):
    """Raised on upstream non-404 errors, invalid payloads, or unsafe metadata."""


@dataclass(frozen=True)
class HttpResult:
    status: int
    body: bytes
    url: str


@dataclass(frozen=True)
class ProductSyncResult:
    product: str
    status: str  # "unchanged" | "updated" | "created" | "drifted" | "skipped_not_found"
    version: str | None = None
    channel: str | None = None
    formula_path: str = ""
    reason: str = ""
    diff: str = ""


HttpFetcher = Callable[[str, dict[str, str]], HttpResult]


def default_http_fetch(url: str, headers: dict[str, str], timeout: int = 20) -> HttpResult:
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return HttpResult(status=int(resp.status), body=resp.read(), url=url)
    except urllib.error.HTTPError as exc:
        body = exc.read() if exc.fp is not None else b""
        return HttpResult(status=int(exc.code), body=body, url=url)
    except urllib.error.URLError as exc:
        raise SyncError(f"Network error fetching {url}: {exc.reason}") from exc
    except TimeoutError as exc:
        raise SyncError(f"Timed out fetching {url}") from exc


def validate_version(raw: Any, label: str) -> str:
    if not isinstance(raw, str):
        raise SyncError(f"{label}: version is missing or not a string")
    value = raw.strip()
    if value.startswith("v") and VERSION_RE.match(value[1:]):
        value = value[1:]
    if not VERSION_RE.match(value) or any(tok in value for tok in UNSAFE_RUBY_CHARS):
        raise SyncError(f"{label}: invalid or unsafe version {raw!r}")
    return value


def validate_sha256(raw: Any, label: str) -> str:
    if not isinstance(raw, str):
        raise SyncError(f"{label}: sha256 is missing or not a string")
    value = raw.strip().lower()
    if value.startswith("sha256:"):
        value = value[len("sha256:") :]
    if not SHA256_RE.match(value):
        raise SyncError(f"{label}: invalid sha256 digest {raw!r}")
    return value


def validate_https_url(
    raw: Any,
    label: str,
    allowed_hosts: frozenset[str] | None = None,
) -> str:
    if not isinstance(raw, str):
        raise SyncError(f"{label}: url is missing or not a string")
    value = raw.strip()
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in value):
        raise SyncError(f"{label}: URL contains whitespace or control characters: {raw!r}")
    if "#" in value or any(tok in value for tok in UNSAFE_RUBY_CHARS):
        raise SyncError(f"{label}: URL contains unsafe characters for Ruby string literal: {raw!r}")
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or not parsed.path:
        raise SyncError(f"{label}: URL must be a valid https:// URL, got {raw!r}")
    if parsed.username is not None or parsed.password is not None or parsed.fragment:
        raise SyncError(f"{label}: URL must not include credentials or fragment: {raw!r}")
    host = (parsed.hostname or "").lower()
    if not host:
        raise SyncError(f"{label}: URL missing hostname: {raw!r}")
    if allowed_hosts is not None and host not in allowed_hosts:
        raise SyncError(
            f"{label}: URL host {host!r} is not in allowlist {sorted(allowed_hosts)}"
        )
    return value


def fetch_json(
    fetcher: HttpFetcher,
    url: str,
    headers: dict[str, str],
) -> tuple[int, Any]:
    res = fetcher(url, headers)
    if res.status == 404:
        return 404, None
    if res.status != 200:
        snippet = res.body[:200].decode("utf-8", errors="replace").strip()
        raise SyncError(f"HTTP {res.status} from {url}: {snippet}")
    try:
        return 200, json.loads(res.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SyncError(f"Invalid JSON from {url}: {exc}") from exc


def normalize_os(raw_os: Any, filename: str) -> str | None:
    if isinstance(raw_os, str):
        val = raw_os.strip().lower()
        if val in ("darwin", "macos", "osx"):
            return "darwin"
        if val == "linux":
            return "linux"
        if val in ("windows", "win", "win32", "win64"):
            return "windows"
    lower = filename.lower()
    if re.search(r"(?:^|[-_.])(darwin|macos|osx)(?:[-_.]|$)", lower):
        return "darwin"
    if re.search(r"(?:^|[-_.])linux(?:[-_.]|$)", lower):
        return "linux"
    if re.search(r"(?:^|[-_.])(windows|win|win32|win64)(?:[-_.]|$)", lower):
        return "windows"
    return None


def normalize_arch(raw_arch: Any, filename: str) -> str | None:
    if isinstance(raw_arch, str):
        val = raw_arch.strip().lower()
        if val in ("arm64", "aarch64"):
            return "arm64"
        if val in ("amd64", "x86_64", "x64"):
            return "amd64"
    lower = filename.lower()
    if re.search(r"(?:^|[-_.])(arm64|aarch64)(?:[-_.]|$)", lower):
        return "arm64"
    if re.search(r"(?:^|[-_.])(amd64|x86_64|x64)(?:[-_.]|$)", lower):
        return "amd64"
    return None


# -------------------------------------------------------------------------- img


def select_img_cli_targets(payload: dict[str, Any]) -> tuple[str, dict[tuple[str, str], tuple[str, str]]]:
    release = payload.get("release")
    if not isinstance(release, dict):
        raise SyncError("img: payload missing release object")
    version = validate_version(release.get("version"), "img")

    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list):
        raise SyncError("img: payload missing artifacts list")

    targets: dict[tuple[str, str], tuple[str, str]] = {}
    for art in artifacts:
        if not isinstance(art, dict):
            continue
        if art.get("role") == "pointer":
            continue
        filename = str(art.get("filename") or "").strip()
        lower = filename.lower()
        if not filename:
            continue
        if lower.startswith("checksum") or any(lower.endswith(ext) for ext in IMG_NON_CLI_EXTS):
            continue
        if re.search(r"(?:^|[-_.])(desktop|gui)(?:[-_.]|$)", lower):
            continue
        if not (lower.endswith(".tar.gz") or lower.endswith(".tgz")):
            continue

        os_name = normalize_os(art.get("os"), filename)
        arch = normalize_arch(art.get("arch"), filename)
        if os_name not in ("darwin", "linux") or arch not in ("arm64", "amd64"):
            continue

        cdn_url = validate_https_url(
            art.get("cdn_url"), f"img ({filename})", allowed_hosts=PLATFORM_CDN_ALLOWED_HOSTS
        )
        sha256 = validate_sha256(art.get("sha256"), f"img ({filename})")
        key = (os_name, arch)
        if key in targets:
            raise SyncError(f"img: duplicate CLI artifact for target {os_name}/{arch}: {filename}")
        targets[key] = (cdn_url, sha256)

    if not targets:
        raise SyncError(f"img v{version}: no matching macOS/Linux CLI tarball artifacts found")
    return version, targets


def render_img_formula(version: str, targets: dict[tuple[str, str], tuple[str, str]]) -> str:
    lines: list[str] = [
        "class Img < Formula",
        '  desc "Native image hosting, gallery management, and local processing CLI"',
        '  homepage "https://becomeopc.com/img"',
        f'  version "{version}"',
        "",
    ]

    mac_arm = targets.get(("darwin", "arm64"))
    mac_intel = targets.get(("darwin", "amd64"))
    if mac_arm or mac_intel:
        lines.append("  on_macos do")
        if mac_arm:
            lines.extend(
                [
                    "    on_arm do",
                    f'      url "{mac_arm[0]}"',
                    f'      sha256 "{mac_arm[1]}"',
                    "    end",
                ]
            )
        if mac_intel:
            lines.extend(
                [
                    "    on_intel do",
                    f'      url "{mac_intel[0]}"',
                    f'      sha256 "{mac_intel[1]}"',
                    "    end",
                ]
            )
        lines.append("  end")
        lines.append("")

    linux_arm = targets.get(("linux", "arm64"))
    linux_intel = targets.get(("linux", "amd64"))
    if linux_arm or linux_intel:
        lines.append("  on_linux do")
        if linux_arm:
            lines.extend(
                [
                    "    on_arm do",
                    f'      url "{linux_arm[0]}"',
                    f'      sha256 "{linux_arm[1]}"',
                    "    end",
                ]
            )
        if linux_intel:
            lines.extend(
                [
                    "    on_intel do",
                    f'      url "{linux_intel[0]}"',
                    f'      sha256 "{linux_intel[1]}"',
                    "    end",
                ]
            )
        lines.append("  end")
        lines.append("")

    lines.extend(
        [
            "  def install",
            '    bin.install "img"',
            "  end",
            "",
            "  test do",
            '    assert_match version.to_s, shell_output("#{bin}/img version")',
            "  end",
            "end",
            "",
        ]
    )
    return "\n".join(lines)


def fetch_img_formula(api_base: str, fetcher: HttpFetcher) -> tuple[str | None, str | None, str | None, str]:
    url = f"{api_base.rstrip('/')}/products/img/latest"
    status, payload = fetch_json(fetcher, url, {"Accept": "application/json", "User-Agent": "becomeopc-homebrew-tap-sync/1.0"})
    if status == 404:
        return None, None, None, f"No published stable release for img (404 from {url})"
    if not isinstance(payload, dict):
        raise SyncError(f"img: unexpected JSON payload type from {url}")
    version, targets = select_img_cli_targets(payload)
    channel = str((payload.get("release") or {}).get("channel") or "stable")
    return version, channel, render_img_formula(version, targets), ""


# ----------------------------------------------------------------- trendpublish


def select_trendpublish_bundle(payload: dict[str, Any]) -> tuple[str, str, str, str]:
    release = payload.get("release")
    if not isinstance(release, dict):
        raise SyncError("trendpublish: payload missing release object")
    version = validate_version(release.get("version"), "trendpublish")
    channel = str(release.get("channel") or "stable").strip()

    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list):
        raise SyncError("trendpublish: payload missing artifacts list")

    candidates: list[tuple[int, str, str, str]] = []
    for art in artifacts:
        if not isinstance(art, dict):
            continue
        if art.get("role") == "pointer":
            continue
        filename = str(art.get("filename") or "").strip()
        lower = filename.lower()
        if not filename:
            continue
        if "extension" in lower or lower.startswith("checksum"):
            continue
        if any(lower.endswith(ext) for ext in TRENDPUBLISH_EXCLUDED_EXTS):
            continue
        if not (lower.endswith(".tgz") or lower.endswith(".tar.gz")):
            continue

        cdn_url = validate_https_url(
            art.get("cdn_url"),
            f"trendpublish ({filename})",
            allowed_hosts=PLATFORM_CDN_ALLOWED_HOSTS,
        )
        sha256 = validate_sha256(art.get("sha256"), f"trendpublish ({filename})")

        # Prefer npm-pack `.tgz` tarball (or bundle-named tarball) over generic `.tar.gz`.
        rank = 2
        if lower.endswith(".tgz"):
            rank = 0
        elif "bundle" in lower or "cli" in lower:
            rank = 1
        candidates.append((rank, filename, cdn_url, sha256))

    if not candidates:
        raise SyncError(f"trendpublish v{version} ({channel}): no bundle (.tgz/.tar.gz) artifact found")

    candidates.sort(key=lambda item: (item[0], item[1]))
    _, _, cdn_url, sha256 = candidates[0]
    return version, channel, cdn_url, sha256


def render_trendpublish_formula(version: str, url: str, sha256: str) -> str:
    return f"""class Trendpublish < Formula
  desc "Self-hosted content generation and multi-channel publishing CLI"
  homepage "https://becomeopc.com/trendpublish"
  url "{url}"
  version "{version}"
  sha256 "{sha256}"
  license "MIT"

  depends_on "node@24"

  def install
    node = Formula["node@24"]
    ENV.prepend_path "PATH", node.opt_bin

    (libexec/"lib").mkpath
    system node.opt_bin/"npm", "install",
           "--global",
           "--prefix=#{{libexec}}",
           "--no-fund",
           "--no-audit",
           cached_download

    prebuilds = libexec/"lib/node_modules/@becomeopc/trendpublish/node_modules/better-sqlite3/prebuilds"
    if prebuilds.exist?
      arch = Hardware::CPU.arm? ? "arm64" : "x64"
      keep = OS.mac? ? ["darwin-#{{arch}}.node"] : ["linux-#{{arch}}.node", "linuxmusl-#{{arch}}.node"]
      prebuilds.glob("*.node").each do |file|
        file.unlink unless keep.include?(file.basename.to_s)
      end
    end

    (bin/"trendpublish").write_env_script(
      libexec/"bin/trendpublish",
      PATH: "#{{node.opt_bin}}:$PATH",
    )
  end

  def caveats
    <<~EOS
      Initialize and start the background service:
        trendpublish init && trendpublish daemon start
        trendpublish open

      Optional: enable login autostart (launchd / systemd user unit):
        trendpublish service install

      After upgrading with `brew upgrade`, restart the running daemon:
        trendpublish daemon restart
    EOS
  end

  test do
    assert_match "TrendPublish", shell_output("#{{bin}}/trendpublish help")
    node_bin = formula_opt_bin("node@24")/"node"
    pkg_dir = libexec/"lib/node_modules/@becomeopc/trendpublish"
    system node_bin, "-e",
           "import {{ createRequire }} from 'node:module';" \\
           "const r = createRequire('#{{pkg_dir}}/package.json');" \\
           "const Database = r('better-sqlite3');" \\
           "const db = new Database(':memory:');" \\
           "db.prepare('SELECT 1').get();" \\
           "db.close();" \\
           "r('sharp');"
  end
end
"""


def fetch_trendpublish_formula(
    api_base: str, fetcher: HttpFetcher
) -> tuple[str | None, str | None, str | None, str]:
    headers = {"Accept": "application/json", "User-Agent": "becomeopc-homebrew-tap-sync/1.0"}
    next_url = f"{api_base.rstrip('/')}/products/trendpublish/latest?channel=next"
    status, payload = fetch_json(fetcher, next_url, headers)
    if status == 404:
        stable_url = f"{api_base.rstrip('/')}/products/trendpublish/latest"
        status, payload = fetch_json(fetcher, stable_url, headers)
        if status == 404:
            return (
                None,
                None,
                None,
                f"No published next or stable release for trendpublish (404 from {next_url} and {stable_url})",
            )
    if not isinstance(payload, dict):
        raise SyncError("trendpublish: unexpected JSON payload type")
    version, channel, cdn_url, sha256 = select_trendpublish_bundle(payload)
    return version, channel, render_trendpublish_formula(version, cdn_url, sha256), ""


# --------------------------------------------------------------------- memvault


def parse_sha256sums(text: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) >= 2:
            digest = parts[0].strip().lower()
            filename = parts[-1].lstrip("*").strip()
            if filename.startswith("./"):
                filename = filename[2:]
            if SHA256_RE.match(digest) and filename:
                mapping[filename] = digest
    return mapping


def render_memvault_formula(version: str, targets: dict[tuple[str, str], tuple[str, str]]) -> str:
    mac_arm = targets[("darwin", "arm64")]
    mac_intel = targets[("darwin", "amd64")]
    linux_arm = targets[("linux", "arm64")]
    linux_intel = targets[("linux", "amd64")]
    return f"""class Memvault < Formula
  desc "Local session memory and conversation archive"
  homepage "https://github.com/liyown/memvault"
  version "{version}"
  license "MIT"

  if OS.mac? && Hardware::CPU.arm?
    url "{mac_arm[0]}"
    sha256 "{mac_arm[1]}"
  elsif OS.mac? && Hardware::CPU.intel?
    url "{mac_intel[0]}"
    sha256 "{mac_intel[1]}"
  elsif OS.linux? && Hardware::CPU.arm? && Hardware::CPU.is_64_bit?
    url "{linux_arm[0]}"
    sha256 "{linux_arm[1]}"
  elsif OS.linux? && Hardware::CPU.intel?
    url "{linux_intel[0]}"
    sha256 "{linux_intel[1]}"
  end

  def install
    bin.install "memvault"
  end

  test do
    assert_equal version.to_s, shell_output("#{{bin}}/memvault version").strip
  end
end
"""


def fetch_memvault_formula(
    github_api_base: str,
    fetcher: HttpFetcher,
    repo: str = DEFAULT_MEMVAULT_REPO,
    github_token: str | None = None,
) -> tuple[str | None, str | None, str | None, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "becomeopc-homebrew-tap-sync/1.0",
    }
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"

    url = f"{github_api_base.rstrip('/')}/repos/{repo}/releases/latest"
    status, payload = fetch_json(fetcher, url, headers)
    if status == 404:
        return None, None, None, f"No published GitHub release for {repo} (404 from {url})"
    if not isinstance(payload, dict):
        raise SyncError(f"memvault: unexpected JSON payload type from {url}")
    if payload.get("draft") or payload.get("prerelease"):
        return None, None, None, f"Latest GitHub release for {repo} is draft/prerelease; skipping"

    version = validate_version(payload.get("tag_name"), "memvault")
    assets = payload.get("assets")
    if not isinstance(assets, list):
        raise SyncError(f"memvault v{version}: missing assets list")

    by_name: dict[str, dict[str, Any]] = {}
    for asset in assets:
        if isinstance(asset, dict) and isinstance(asset.get("name"), str):
            by_name[asset["name"]] = asset

    checksums_fallback: dict[str, str] | None = None
    expected_assets = {
        ("darwin", "arm64"): f"memvault_{version}_darwin_arm64.tar.gz",
        ("darwin", "amd64"): f"memvault_{version}_darwin_amd64.tar.gz",
        ("linux", "arm64"): f"memvault_{version}_linux_arm64.tar.gz",
        ("linux", "amd64"): f"memvault_{version}_linux_amd64.tar.gz",
    }

    targets: dict[tuple[str, str], tuple[str, str]] = {}
    for target_key, asset_name in expected_assets.items():
        asset = by_name.get(asset_name)
        if not asset:
            raise SyncError(f"memvault v{version}: missing expected release asset {asset_name}")
        download_url = validate_https_url(
            asset.get("browser_download_url"),
            f"memvault ({asset_name})",
            allowed_hosts=GITHUB_RELEASE_ALLOWED_HOSTS,
        )

        raw_digest = asset.get("digest")
        if isinstance(raw_digest, str) and raw_digest.strip():
            sha256 = validate_sha256(raw_digest, f"memvault ({asset_name})")
        else:
            if checksums_fallback is None:
                sums_asset = by_name.get("SHA256SUMS")
                if not sums_asset:
                    raise SyncError(
                        f"memvault v{version}: asset {asset_name} lacks digest and SHA256SUMS asset is missing"
                    )
                sums_url = validate_https_url(
                    sums_asset.get("browser_download_url"),
                    "memvault (SHA256SUMS)",
                    allowed_hosts=GITHUB_RELEASE_ALLOWED_HOSTS,
                )
                sums_res = fetcher(sums_url, {"User-Agent": "becomeopc-homebrew-tap-sync/1.0"})
                if sums_res.status != 200:
                    raise SyncError(f"memvault v{version}: failed to fetch SHA256SUMS (HTTP {sums_res.status})")
                try:
                    sums_text = sums_res.body.decode("utf-8", errors="strict")
                except UnicodeDecodeError as exc:
                    raise SyncError(f"memvault v{version}: SHA256SUMS is not valid UTF-8: {exc}") from exc
                checksums_fallback = parse_sha256sums(sums_text)
            if asset_name not in checksums_fallback:
                raise SyncError(f"memvault v{version}: {asset_name} missing from SHA256SUMS")
            sha256 = validate_sha256(checksums_fallback[asset_name], f"memvault ({asset_name})")

        targets[target_key] = (download_url, sha256)

    return version, "github-release", render_memvault_formula(version, targets), ""


# ------------------------------------------------------------------ orchestration


def build_diff(existing: str | None, rendered: str, rel_path: str) -> str:
    old_lines = (existing or "").splitlines(keepends=True)
    new_lines = rendered.splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
        )
    )


def format_commit_message(results: list[ProductSyncResult]) -> str:
    changed = [r for r in results if r.status in ("updated", "created") and r.version]
    if not changed:
        return ""
    parts = [f"{r.product} to {r.version}" for r in changed]
    return f"chore(formula): update {', '.join(parts)}"


def sync_formulae(
    *,
    formula_dir: Path,
    mode: str,
    products: list[str],
    api_base: str = DEFAULT_API_BASE,
    github_api_base: str = DEFAULT_GITHUB_API_BASE,
    memvault_repo: str = DEFAULT_MEMVAULT_REPO,
    github_token: str | None = None,
    fetcher: HttpFetcher = default_http_fetch,
) -> list[ProductSyncResult]:
    results: list[ProductSyncResult] = []
    formula_dir.mkdir(parents=True, exist_ok=True)

    for product in products:
        if product == "img":
            version, channel, rendered, skip_reason = fetch_img_formula(api_base, fetcher)
        elif product == "trendpublish":
            version, channel, rendered, skip_reason = fetch_trendpublish_formula(api_base, fetcher)
        elif product == "memvault":
            version, channel, rendered, skip_reason = fetch_memvault_formula(
                github_api_base, fetcher, repo=memvault_repo, github_token=github_token
            )
        else:
            raise SyncError(f"Unknown product: {product}")

        formula_path = formula_dir / f"{product}.rb"
        rel_path = f"Formula/{product}.rb"

        if rendered is None:
            results.append(
                ProductSyncResult(
                    product=product,
                    status="skipped_not_found",
                    formula_path=str(formula_path),
                    reason=skip_reason,
                )
            )
            continue

        existing = formula_path.read_text(encoding="utf-8") if formula_path.exists() else None
        if existing == rendered:
            results.append(
                ProductSyncResult(
                    product=product,
                    status="unchanged",
                    version=version,
                    channel=channel,
                    formula_path=str(formula_path),
                )
            )
            continue

        diff = build_diff(existing, rendered, rel_path)
        if mode == "check":
            results.append(
                ProductSyncResult(
                    product=product,
                    status="drifted",
                    version=version,
                    channel=channel,
                    formula_path=str(formula_path),
                    reason=f"{rel_path} differs from upstream {product} v{version} ({channel})",
                    diff=diff,
                )
            )
            continue

        status_label = "created" if existing is None else "updated"
        if mode == "apply":
            formula_path.write_text(rendered, encoding="utf-8")

        results.append(
            ProductSyncResult(
                product=product,
                status=status_label,
                version=version,
                channel=channel,
                formula_path=str(formula_path),
                diff=diff,
            )
        )

    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sync and drift-check BecomeOPC Homebrew formulae from release metadata."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Write updated formulae to Formula/ (default).",
    )
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview formula diffs without writing files.",
    )
    mode_group.add_argument(
        "--check",
        action="store_true",
        help="Verify formulae match upstream metadata; exit non-zero on drift.",
    )
    parser.add_argument(
        "--only",
        default=",".join(ALL_PRODUCTS),
        help=f"Comma-separated products to process (default: {','.join(ALL_PRODUCTS)}).",
    )
    parser.add_argument(
        "--api-base",
        default=os.environ.get("BECOMEOPC_RELEASES_API_BASE", DEFAULT_API_BASE),
        help="BecomeOPC public releases API base URL.",
    )
    parser.add_argument(
        "--github-api-base",
        default=os.environ.get("GITHUB_API_BASE", DEFAULT_GITHUB_API_BASE),
        help="GitHub REST API base URL (used for memvault).",
    )
    parser.add_argument(
        "--formula-dir",
        default="Formula",
        help="Directory containing Homebrew formulae (default: Formula).",
    )
    parser.add_argument(
        "--commit-message-out",
        default="",
        help="Optional path to write the suggested git commit message when changes exist.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print structured JSON summary to stdout.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    mode = "check" if args.check else ("dry-run" if args.dry_run else "apply")
    products = [p.strip() for p in args.only.split(",") if p.strip()]
    unknown = [p for p in products if p not in ALL_PRODUCTS]
    if unknown:
        print(f"error: unknown products: {', '.join(unknown)}", file=sys.stderr)
        return 2

    github_token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None

    try:
        results = sync_formulae(
            formula_dir=Path(args.formula_dir),
            mode=mode,
            products=products,
            api_base=args.api_base,
            github_api_base=args.github_api_base,
            github_token=github_token,
        )
    except SyncError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    commit_msg = format_commit_message(results)
    if args.commit_message_out:
        Path(args.commit_message_out).write_text(commit_msg, encoding="utf-8")

    if args.json:
        print(
            json.dumps(
                {
                    "mode": mode,
                    "commit_message": commit_msg,
                    "results": [r.__dict__ for r in results],
                },
                indent=2,
            )
        )
    else:
        for res in results:
            if res.status == "skipped_not_found":
                print(f"[SKIP] {res.product}: {res.reason}")
            elif res.status == "unchanged":
                print(f"[OK] {res.product}: up to date (v{res.version}, {res.channel})")
            elif res.status in ("updated", "created"):
                prefix = "DRY-RUN" if mode == "dry-run" else res.status.upper()
                print(f"[{prefix}] {res.product}: v{res.version} ({res.channel}) -> {res.formula_path}")
                if res.diff:
                    print(res.diff, end="")
            elif res.status == "drifted":
                print(f"[DRIFT] {res.product}: {res.reason}", file=sys.stderr)
                if res.diff:
                    print(res.diff, end="", file=sys.stderr)

    drifted = [r for r in results if r.status == "drifted"]
    if drifted:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
