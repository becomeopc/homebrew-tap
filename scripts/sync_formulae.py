#!/usr/bin/env python3
"""Synchronize and drift-check BecomeOPC Homebrew formulae and casks from release metadata.

Sources:
- BecomeOPC public release API products (`img`, `trendpublish`, `img-cask`, `shima`):
  query `GET /products/<slug>/latest` (default `stable` channel) first, falling back to
  `GET /products/<slug>/latest?channel=next` ONLY on HTTP 404.
  - `img` -> `Formula/img.rb`
  - `trendpublish` -> `Formula/trendpublish.rb`
  - `img-cask` -> `Casks/img.rb`
  - `shima` -> `Casks/shima.rb`
- `memvault`: GitHub Releases API (`GET /repos/liyown/memvault/releases/latest`), using
  per-asset `digest` with `SHA256SUMS` fallback (zero cross-repo deploy keys) -> `Formula/memvault.rb`.

Behavior when upstream has no published release (HTTP 404 on both `stable` and `next`,
or 404 on GitHub Releases):
- Skips the product cleanly, preserves any existing formula/cask untouched, never writes a
  placeholder or broken file, logs the skip reason, and does not fail the run.
"""

from __future__ import annotations

import argparse
import difflib
import http.client
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

DEFAULT_API_BASE = "https://becomeopc.com/api/v1/releases/public"
DEFAULT_GITHUB_API_BASE = "https://api.github.com"
DEFAULT_MEMVAULT_REPO = "liyown/memvault"
ALL_PRODUCTS = ("img", "trendpublish", "memvault", "img-cask", "shima")
CASK_TOKENS: dict[str, str] = {
    "img-cask": "img",
    "shima": "shima",
}
ARCH_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+\Z")
CASK_ARCHIVE_EXTS: tuple[tuple[str, int], ...] = (
    (".zip", 0),
    (".dmg", 1),
)
CASK_EXCLUDED_EXTS = (
    ".sha256",
    ".sha512",
    ".sig",
    ".asc",
    ".txt",
    ".json",
    ".appinstaller",
    ".app.tar.gz",
    ".appimage.tar.gz",
    ".tar.gz",
    ".tgz",
    ".exe",
    ".msi",
    ".msix",
    ".msixbundle",
    ".deb",
    ".rpm",
    ".appimage",
    ".pkg",
)

MAX_REDIRECTS = 5
MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MiB

PLATFORM_CDN_ALLOWED_HOSTS = frozenset({"downloads.becomeopc.com"})
PLATFORM_DOWNLOAD_ALLOWED_HOSTS = frozenset({"becomeopc.com"})
DEFAULT_DOWNLOAD_ORIGIN = "https://becomeopc.com"
GITHUB_RELEASE_ALLOWED_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)

SHA256_RE = re.compile(r"^[0-9a-f]{64}\Z")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?\Z")
UNSAFE_RUBY_CHARS = ('"', "\\", "\n", "\r", "#{", "#@", "#$")

IMG_NON_CLI_EXTS = (
    ".app.tar.gz",
    ".appimage.tar.gz",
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
    kind: str = "formula"  # "formula" | "cask"


HttpFetcher = Callable[[str, dict[str, str]], HttpResult]


class _StrictRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(
        self,
        *,
        initial_scheme: str,
        initial_netloc: str,
        allowed_hosts: frozenset[str],
        max_redirects: int = MAX_REDIRECTS,
    ) -> None:
        super().__init__()
        self._initial_scheme = initial_scheme
        self._initial_netloc = initial_netloc
        self._allowed_hosts = allowed_hosts
        self._max_redirects = max_redirects
        self._hops = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        self._hops += 1
        if self._hops > self._max_redirects:
            raise SyncError(f"Too many redirects (>{self._max_redirects}) fetching {req.full_url}")

        target_url = urllib.parse.urljoin(req.full_url, newurl)
        target = urllib.parse.urlparse(target_url)
        target_host = (target.hostname or "").lower()

        if target.username is not None or target.password is not None:
            raise SyncError(f"Refusing redirect with credentials: {target_url!r}")

        if self._initial_scheme == "https":
            if target.scheme != "https":
                raise SyncError(f"Refusing non-HTTPS redirect from {req.full_url} to {target_url!r}")
            if target.port not in (None, 443):
                raise SyncError(f"Refusing redirect to non-default port: {target_url!r}")
            if target_host not in self._allowed_hosts:
                raise SyncError(
                    f"Refusing redirect to host {target_host!r} outside allowlist {sorted(self._allowed_hosts)}"
                )
        elif self._initial_scheme == "http" and target_host in ("127.0.0.1", "localhost"):
            if target.scheme != "http" or target.netloc != self._initial_netloc:
                raise SyncError(f"Refusing loopback redirect outside origin: {target_url!r}")
        else:
            raise SyncError(f"Refusing redirect for unsupported scheme: {target_url!r}")

        next_req = super().redirect_request(req, fp, code, msg, headers, target_url)
        if next_req is None:
            return None

        current_host = (urllib.parse.urlparse(req.full_url).hostname or "").lower()
        if target_host != current_host:
            for hdr_name in list(next_req.headers.keys()):
                if hdr_name.lower() == "authorization":
                    next_req.remove_header(hdr_name)
            for hdr_name in list(next_req.unredirected_hdrs.keys()):
                if hdr_name.lower() == "authorization":
                    del next_req.unredirected_hdrs[hdr_name]

        return next_req


def _read_bounded(stream: Any, url: str, max_bytes: int = MAX_RESPONSE_BYTES) -> bytes:
    data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise SyncError(f"Response from {url} exceeded {max_bytes} bytes")
    return data


def default_http_fetch(
    url: str,
    headers: dict[str, str],
    timeout: int = 20,
    allowed_redirect_hosts: frozenset[str] | None = None,
) -> HttpResult:
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if allowed_redirect_hosts is None:
        if host in GITHUB_RELEASE_ALLOWED_HOSTS:
            allowed_hosts = GITHUB_RELEASE_ALLOWED_HOSTS
        else:
            allowed_hosts = frozenset({host}) if host else frozenset()
    else:
        allowed_hosts = allowed_redirect_hosts

    opener = urllib.request.build_opener(
        _StrictRedirectHandler(
            initial_scheme=parsed.scheme.lower(),
            initial_netloc=parsed.netloc,
            allowed_hosts=allowed_hosts,
        )
    )
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = _read_bounded(resp, url)
            return HttpResult(status=int(resp.status), body=body, url=resp.geturl())
    except SyncError:
        raise
    except urllib.error.HTTPError as exc:
        body = _read_bounded(exc.fp, url) if exc.fp is not None else b""
        return HttpResult(status=int(exc.code), body=body, url=exc.geturl() or url)
    except urllib.error.URLError as exc:
        raise SyncError(f"Network error fetching {url}: {exc.reason}") from exc
    except (http.client.HTTPException, TimeoutError, OSError) as exc:
        raise SyncError(f"Network error fetching {url}: {exc}") from exc


def validate_version(raw: Any, label: str) -> str:
    if not isinstance(raw, str):
        raise SyncError(f"{label}: version is missing or not a string")
    value = raw.strip()
    if value.startswith("v") and VERSION_RE.fullmatch(value[1:]):
        value = value[1:]
    if not VERSION_RE.fullmatch(value) or any(tok in value for tok in UNSAFE_RUBY_CHARS):
        raise SyncError(f"{label}: invalid or unsafe version {raw!r}")
    return value


def validate_sha256(raw: Any, label: str) -> str:
    if not isinstance(raw, str):
        raise SyncError(f"{label}: sha256 is missing or not a string")
    value = raw.strip().lower()
    if value.startswith("sha256:"):
        value = value[len("sha256:") :]
    if not SHA256_RE.fullmatch(value):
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
    if not value or any(ord(ch) < 0x21 or ord(ch) > 0x7E for ch in value):
        raise SyncError(f"{label}: URL contains whitespace, control, or non-ASCII characters: {raw!r}")
    if "#" in value or any(tok in value for tok in UNSAFE_RUBY_CHARS):
        raise SyncError(f"{label}: URL contains unsafe characters for Ruby string literal: {raw!r}")
    parsed = urllib.parse.urlparse(value)
    if parsed.scheme != "https" or not parsed.netloc or not parsed.path:
        raise SyncError(f"{label}: URL must be a valid https:// URL, got {raw!r}")
    if parsed.port not in (None, 443):
        raise SyncError(f"{label}: URL must not specify a non-default port: {raw!r}")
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


def verify_url_matches_filename(url: str, filename: str, label: str) -> None:
    path_name = urllib.parse.unquote(urllib.parse.urlparse(url).path.rsplit("/", 1)[-1])
    if path_name != filename:
        raise SyncError(f"{label}: URL basename {path_name!r} does not match filename {filename!r}")


def build_platform_download_url(
    art: dict[str, Any],
    *,
    product_slug: str,
    version: str,
    filename: str,
    label: str,
) -> str:
    """Validate release metadata and return the version-pinned /dl redirect URL.

    Routing Homebrew formulae/casks through `/dl/<product>/v<version>/<filename>`
    counts installs on the BecomeOPC release platform while 302-redirecting to the
    exact immutable CDN object (preserving SHA-256 and preventing drift against
    mutable `latest`/`next` refs when a new version ships before `brew update`).
    """
    cdn_url = validate_https_url(
        art.get("cdn_url"), label, allowed_hosts=PLATFORM_CDN_ALLOWED_HOSTS
    )
    verify_url_matches_filename(cdn_url, filename, label)

    raw_download_url = art.get("download_url")
    if raw_download_url is not None:
        validated_dl = validate_https_url(
            raw_download_url, label, allowed_hosts=PLATFORM_DOWNLOAD_ALLOWED_HOSTS
        )
        verify_url_matches_filename(validated_dl, filename, label)
        parsed_dl = urllib.parse.urlparse(validated_dl)
        origin = f"{parsed_dl.scheme}://{parsed_dl.netloc}"
    else:
        origin = DEFAULT_DOWNLOAD_ORIGIN

    encoded_slug = urllib.parse.quote(product_slug, safe="")
    encoded_ref = urllib.parse.quote(f"v{version}", safe="+")
    encoded_file = urllib.parse.quote(filename, safe="")
    versioned_url = f"{origin}/dl/{encoded_slug}/{encoded_ref}/{encoded_file}"
    validated = validate_https_url(
        versioned_url, label, allowed_hosts=PLATFORM_DOWNLOAD_ALLOWED_HOSTS
    )
    verify_url_matches_filename(validated, filename, label)
    return validated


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


PLATFORM_REQUEST_HEADERS = {
    "Accept": "application/json",
    "User-Agent": "becomeopc-homebrew-tap-sync/1.0",
}


def fetch_platform_latest_release(
    api_base: str,
    slug: str,
    fetcher: HttpFetcher,
    *,
    product_label: str,
) -> tuple[dict[str, Any] | None, str, str]:
    """Fetch a BecomeOPC release payload preferring stable, falling back to next ONLY on HTTP 404."""
    base = api_base.rstrip("/")
    stable_url = f"{base}/products/{slug}/latest"
    status, payload = fetch_json(fetcher, stable_url, PLATFORM_REQUEST_HEADERS)
    fetched_url = stable_url
    default_channel = "stable"
    if status == 404:
        next_url = f"{base}/products/{slug}/latest?channel=next"
        status, payload = fetch_json(fetcher, next_url, PLATFORM_REQUEST_HEADERS)
        fetched_url = next_url
        default_channel = "next"
        if status == 404:
            return (
                None,
                "",
                f"No published stable or next release for {product_label} (404 from {stable_url} and {next_url})",
            )
    if not isinstance(payload, dict):
        raise SyncError(f"{product_label}: unexpected JSON payload type from {fetched_url}")
    return payload, default_channel, ""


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
        if val == "universal":
            return "universal"
    lower = filename.lower()
    if re.search(r"(?:^|[-_.])(arm64|aarch64)(?:[-_.]|$)", lower):
        return "arm64"
    if re.search(r"(?:^|[-_.])(amd64|x86_64|x64)(?:[-_.]|$)", lower):
        return "amd64"
    if re.search(r"(?:^|[-_.])universal(?:[-_.]|$)", lower):
        return "universal"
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
        if os_name == "darwin" and arch in ("arm64", "amd64", "universal"):
            pass
        elif os_name == "linux" and arch in ("arm64", "amd64"):
            pass
        else:
            continue

        download_url = build_platform_download_url(
            art,
            product_slug="img",
            version=version,
            filename=filename,
            label=f"img ({filename})",
        )
        sha256 = validate_sha256(art.get("sha256"), f"img ({filename})")
        key = (os_name, arch)
        if key in targets:
            raise SyncError(f"img: duplicate CLI artifact for target {os_name}/{arch}: {filename}")
        targets[key] = (download_url, sha256)

    if not targets:
        raise SyncError(f"img v{version}: no matching macOS/Linux CLI tarball artifacts found")

    has_mac_universal = ("darwin", "universal") in targets
    has_mac_arm = ("darwin", "arm64") in targets
    has_mac_intel = ("darwin", "amd64") in targets
    if has_mac_universal and (has_mac_arm or has_mac_intel):
        raise SyncError(f"img v{version}: ambiguous macOS CLI targets (both universal and arch-specific present)")
    if not has_mac_universal and not (has_mac_arm and has_mac_intel):
        raise SyncError(
            f"img v{version}: incomplete macOS CLI targets; expected both darwin/arm64 and darwin/amd64 (or darwin/universal)"
        )
    return version, targets


def render_img_formula(version: str, targets: dict[tuple[str, str], tuple[str, str]]) -> str:
    lines: list[str] = [
        "class Img < Formula",
        '  desc "Native image hosting, gallery management, and local processing CLI"',
        '  homepage "https://becomeopc.com/img"',
        f'  version "{version}"',
        "",
    ]

    mac_universal = targets.get(("darwin", "universal"))
    mac_arm = targets.get(("darwin", "arm64"))
    mac_intel = targets.get(("darwin", "amd64"))
    if mac_universal or mac_arm or mac_intel:
        lines.append("  on_macos do")
        if mac_universal:
            lines.extend(
                [
                    f'    url "{mac_universal[0]}"',
                    f'    sha256 "{mac_universal[1]}"',
                ]
            )
        else:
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
    payload, default_channel, skip_reason = fetch_platform_latest_release(
        api_base, "img", fetcher, product_label="img"
    )
    if payload is None:
        return None, None, None, skip_reason
    version, targets = select_img_cli_targets(payload)
    channel = str((payload.get("release") or {}).get("channel") or default_channel).strip() or default_channel
    return version, channel, render_img_formula(version, targets), ""


# ----------------------------------------------------------------- trendpublish


def select_trendpublish_bundle(
    payload: dict[str, Any], *, default_channel: str = "stable"
) -> tuple[str, str, str, str]:
    release = payload.get("release")
    if not isinstance(release, dict):
        raise SyncError("trendpublish: payload missing release object")
    version = validate_version(release.get("version"), "trendpublish")
    channel = str(release.get("channel") or default_channel).strip() or default_channel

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
        if re.search(r"(?:^|[-_.])(desktop|gui|source|src)(?:[-_.]|$)", lower):
            continue
        if "trendpublish" not in lower:
            continue
        if any(lower.endswith(ext) for ext in TRENDPUBLISH_EXCLUDED_EXTS):
            continue
        if not (lower.endswith(".tgz") or lower.endswith(".tar.gz")):
            continue

        download_url = build_platform_download_url(
            art,
            product_slug="trendpublish",
            version=version,
            filename=filename,
            label=f"trendpublish ({filename})",
        )
        sha256 = validate_sha256(art.get("sha256"), f"trendpublish ({filename})")

        # Prefer npm-pack `.tgz` tarball (or bundle-named tarball) over generic `.tar.gz`.
        rank = 2
        if lower.endswith(".tgz"):
            rank = 0
        elif "bundle" in lower or "cli" in lower:
            rank = 1
        candidates.append((rank, filename, download_url, sha256))

    if not candidates:
        raise SyncError(f"trendpublish v{version} ({channel}): no bundle (.tgz/.tar.gz) artifact found")

    best_rank = min(item[0] for item in candidates)
    best_candidates = [item for item in candidates if item[0] == best_rank]
    if len(best_candidates) > 1:
        names = ", ".join(sorted(item[1] for item in best_candidates))
        raise SyncError(
            f"trendpublish v{version} ({channel}): ambiguous bundle artifacts at rank {best_rank}: {names}"
        )
    _, _, cdn_url, sha256 = best_candidates[0]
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
    node_bin = Formula["node@24"].opt_bin/"node"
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
    payload, default_channel, skip_reason = fetch_platform_latest_release(
        api_base, "trendpublish", fetcher, product_label="trendpublish"
    )
    if payload is None:
        return None, None, None, skip_reason
    version, channel, cdn_url, sha256 = select_trendpublish_bundle(payload, default_channel=default_channel)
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


# ------------------------------------------------------------------------ casks


def _cask_archive_rank(lower_filename: str) -> int | None:
    if any(lower_filename.endswith(ext) for ext in CASK_EXCLUDED_EXTS):
        return None
    for ext, rank in CASK_ARCHIVE_EXTS:
        if lower_filename.endswith(ext):
            return rank
    return None


def select_macos_cask_targets(
    payload: dict[str, Any],
    *,
    product_slug: str,
    product_label: str,
    require_desktop_marker: bool = False,
) -> tuple[str, dict[str, tuple[str, str]]]:
    release = payload.get("release")
    if not isinstance(release, dict):
        raise SyncError(f"{product_label}: payload missing release object")
    version = validate_version(release.get("version"), product_label)

    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list):
        raise SyncError(f"{product_label}: payload missing artifacts list")

    # Map arch -> rank -> (filename, cdn_url, sha256)
    candidates_by_arch: dict[str, dict[int, tuple[str, str, str]]] = {}
    for art in artifacts:
        if not isinstance(art, dict):
            continue
        if art.get("role") == "pointer":
            continue
        filename = str(art.get("filename") or "").strip()
        lower = filename.lower()
        if not filename or lower.startswith("checksum"):
            continue
        rank = _cask_archive_rank(lower)
        if rank is None:
            continue
        if require_desktop_marker and not re.search(r"(?:^|[-_.])(desktop|gui)(?:[-_.]|$)", lower):
            continue

        os_name = normalize_os(art.get("os"), filename)
        arch = normalize_arch(art.get("arch"), filename)
        if os_name != "darwin" or arch not in ("arm64", "amd64", "universal"):
            continue

        download_url = build_platform_download_url(
            art,
            product_slug=product_slug,
            version=version,
            filename=filename,
            label=f"{product_label} ({filename})",
        )
        sha256 = validate_sha256(art.get("sha256"), f"{product_label} ({filename})")

        arch_ranks = candidates_by_arch.setdefault(arch, {})
        if rank in arch_ranks:
            existing_name = arch_ranks[rank][0]
            raise SyncError(
                f"{product_label}: duplicate macOS cask artifact for arch {arch} at rank {rank}: "
                f"{existing_name}, {filename}"
            )
        arch_ranks[rank] = (filename, download_url, sha256)

    if not candidates_by_arch:
        raise SyncError(f"{product_label} v{version}: no matching macOS desktop archive (.zip/.dmg) found")

    has_universal = "universal" in candidates_by_arch
    has_arm = "arm64" in candidates_by_arch
    has_intel = "amd64" in candidates_by_arch
    if has_universal and (has_arm or has_intel):
        raise SyncError(
            f"{product_label} v{version}: ambiguous macOS cask targets (both universal and arch-specific present)"
        )
    if not has_universal and not (has_arm and has_intel):
        raise SyncError(
            f"{product_label} v{version}: incomplete macOS cask targets; "
            "expected both darwin/arm64 and darwin/amd64 (or darwin/universal)"
        )

    targets: dict[str, tuple[str, str]] = {}
    if has_universal:
        best_rank = min(candidates_by_arch["universal"])
        _, cdn_url, sha256 = candidates_by_arch["universal"][best_rank]
        targets["universal"] = (cdn_url, sha256)
    else:
        shared_ranks = sorted(set(candidates_by_arch["arm64"]) & set(candidates_by_arch["amd64"]))
        if shared_ranks:
            rank = shared_ranks[0]
            _, arm_url, arm_sha = candidates_by_arch["arm64"][rank]
            _, intel_url, intel_sha = candidates_by_arch["amd64"][rank]
        else:
            _, arm_url, arm_sha = candidates_by_arch["arm64"][min(candidates_by_arch["arm64"])]
            _, intel_url, intel_sha = candidates_by_arch["amd64"][min(candidates_by_arch["amd64"])]
        targets["arm64"] = (arm_url, arm_sha)
        targets["amd64"] = (intel_url, intel_sha)

    return version, targets


def templatize_cask_url(url: str, version: str, label: str) -> str:
    if version not in url:
        raise SyncError(f"{label}: cask URL {url!r} does not contain version {version!r}")
    templated = url.replace(version, "#{version}")
    if templated.replace("#{version}", version) != url:
        raise SyncError(f"{label}: failed to safely templatize version in URL {url!r}")
    return templated


def extract_arch_template(arm_url: str, intel_url: str) -> tuple[str, str, str] | None:
    if arm_url == intel_url:
        return None
    delimiters = "/-_."
    min_len = min(len(arm_url), len(intel_url))
    prefix_len = 0
    while prefix_len < min_len and arm_url[prefix_len] == intel_url[prefix_len]:
        prefix_len += 1
    while prefix_len > 0 and arm_url[prefix_len - 1] not in delimiters:
        prefix_len -= 1

    suffix_len = 0
    while (
        suffix_len < (min_len - prefix_len)
        and arm_url[len(arm_url) - 1 - suffix_len] == intel_url[len(intel_url) - 1 - suffix_len]
    ):
        suffix_len += 1
    while suffix_len > 0 and arm_url[len(arm_url) - suffix_len] not in delimiters:
        suffix_len -= 1

    arm_end = len(arm_url) - suffix_len
    intel_end = len(intel_url) - suffix_len
    arm_token = arm_url[prefix_len:arm_end]
    intel_token = intel_url[prefix_len:intel_end]
    if not (ARCH_TOKEN_RE.fullmatch(arm_token) and ARCH_TOKEN_RE.fullmatch(intel_token)):
        return None

    prefix = arm_url[:prefix_len]
    suffix = arm_url[arm_end:] if suffix_len else ""
    template = f"{prefix}#{{arch}}{suffix}"
    if template.replace("#{arch}", arm_token) != arm_url or template.replace("#{arch}", intel_token) != intel_url:
        return None
    return template, arm_token, intel_token


def render_cask(
    *,
    token: str,
    version: str,
    targets: dict[str, tuple[str, str]],
    name: str,
    desc: str,
    homepage: str,
    app_bundle: str,
    depends_on_macos: str,
    uninstall_lines: tuple[str, ...],
    zap_trash: tuple[str, ...],
) -> str:
    lines: list[str] = [f'cask "{token}" do']

    if "universal" in targets:
        uni_url, uni_sha = targets["universal"]
        url_template = templatize_cask_url(uni_url, version, token)
        lines.extend(
            [
                f'  version "{version}"',
                f'  sha256 "{uni_sha}"',
                "",
                f'  url "{url_template}"',
            ]
        )
    else:
        arm_url, arm_sha = targets["arm64"]
        intel_url, intel_sha = targets["amd64"]
        arm_tpl = templatize_cask_url(arm_url, version, token)
        intel_tpl = templatize_cask_url(intel_url, version, token)
        arch_match = extract_arch_template(arm_tpl, intel_tpl)
        if arch_match is not None:
            url_template, arm_token, intel_token = arch_match
            lines.extend(
                [
                    f'  arch arm: "{arm_token}", intel: "{intel_token}"',
                    "",
                    f'  version "{version}"',
                    f'  sha256 arm:   "{arm_sha}",',
                    f'         intel: "{intel_sha}"',
                    "",
                    f'  url "{url_template}"',
                ]
            )
        else:
            lines.extend(
                [
                    f'  version "{version}"',
                    "",
                    "  on_arm do",
                    f'    sha256 "{arm_sha}"',
                    "",
                    f'    url "{arm_tpl}"',
                    "  end",
                    "  on_intel do",
                    f'    sha256 "{intel_sha}"',
                    "",
                    f'    url "{intel_tpl}"',
                    "  end",
                ]
            )

    lines.extend(
        [
            f'  name "{name}"',
            f'  desc "{desc}"',
            f'  homepage "{homepage}"',
            "",
            "  auto_updates true",
            f"  depends_on macos: :{depends_on_macos}",
            "",
            f'  app "{app_bundle}"',
        ]
    )

    if uninstall_lines:
        lines.append("")
        lines.extend(uninstall_lines)

    if zap_trash:
        lines.append("")
        lines.append("  zap trash: [")
        for path in zap_trash:
            lines.append(f'    "{path}",')
        lines.append("  ]")

    lines.append("end")
    lines.append("")
    return "\n".join(lines)


def render_shima_cask(version: str, targets: dict[str, tuple[str, str]]) -> str:
    return render_cask(
        token="shima",
        version=version,
        targets=targets,
        name="Shima",
        desc="Menu-bar OTP and login-link extractor",
        homepage="https://becomeopc.com/shima",
        app_bundle="Shima.app",
        depends_on_macos="ventura",
        uninstall_lines=(
            '  uninstall launchctl: "dev.liyown.shima",',
            '            quit:      "dev.liyown.shima"',
        ),
        zap_trash=(
            "~/Library/Application Support/shima",
            "~/Library/Caches/dev.liyown.shima",
            "~/Library/LaunchAgents/dev.liyown.shima.plist",
            "~/Library/Preferences/dev.liyown.shima.plist",
            "~/Library/Saved Application State/dev.liyown.shima.savedState",
            "~/Library/WebKit/dev.liyown.shima",
        ),
    )


def render_img_cask(version: str, targets: dict[str, tuple[str, str]]) -> str:
    return render_cask(
        token="img",
        version=version,
        targets=targets,
        name="img",
        desc="Native image workspace, gallery manager, and local processor",
        homepage="https://becomeopc.com/img",
        app_bundle="Img.app",
        depends_on_macos="ventura",
        uninstall_lines=('  uninstall quit: "dev.img.desktop"',),
        zap_trash=(
            "~/Library/Application Support/aperture",
            "~/Library/Application Support/img",
            "~/Library/Caches/img",
            "~/Library/Preferences/dev.img.desktop.plist",
            "~/Library/Saved Application State/dev.img.desktop.savedState",
        ),
    )


def fetch_shima_cask(api_base: str, fetcher: HttpFetcher) -> tuple[str | None, str | None, str | None, str]:
    payload, default_channel, skip_reason = fetch_platform_latest_release(
        api_base, "shima", fetcher, product_label="shima"
    )
    if payload is None:
        return None, None, None, skip_reason
    version, targets = select_macos_cask_targets(
        payload, product_slug="shima", product_label="shima", require_desktop_marker=False
    )
    channel = str((payload.get("release") or {}).get("channel") or default_channel).strip() or default_channel
    return version, channel, render_shima_cask(version, targets), ""


def fetch_img_cask(api_base: str, fetcher: HttpFetcher) -> tuple[str | None, str | None, str | None, str]:
    payload, default_channel, skip_reason = fetch_platform_latest_release(
        api_base, "img", fetcher, product_label="img-cask"
    )
    if payload is None:
        return None, None, None, skip_reason
    version, targets = select_macos_cask_targets(
        payload, product_slug="img", product_label="img-cask", require_desktop_marker=True
    )
    channel = str((payload.get("release") or {}).get("channel") or default_channel).strip() or default_channel
    return version, channel, render_img_cask(version, targets), ""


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
    formula_changed = [r for r in changed if r.kind == "formula"]
    cask_changed = [r for r in changed if r.kind == "cask"]
    if formula_changed and not cask_changed:
        parts = [f"{r.product} to {r.version}" for r in formula_changed]
        return f"chore(formula): update {', '.join(parts)}"
    if cask_changed and not formula_changed:
        parts = [f"{CASK_TOKENS.get(r.product, r.product)} to {r.version}" for r in cask_changed]
        return f"chore(cask): update {', '.join(parts)}"
    parts = [f"{r.product} to {r.version}" for r in formula_changed]
    parts.extend(f"{CASK_TOKENS.get(r.product, r.product)} cask to {r.version}" for r in cask_changed)
    return f"chore(tap): update {', '.join(parts)}"


def _write_atomic(path: Path, content: str) -> None:
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def sync_formulae(
    *,
    formula_dir: Path,
    mode: str,
    products: list[str],
    cask_dir: Path | None = None,
    api_base: str = DEFAULT_API_BASE,
    github_api_base: str = DEFAULT_GITHUB_API_BASE,
    memvault_repo: str = DEFAULT_MEMVAULT_REPO,
    github_token: str | None = None,
    fetcher: HttpFetcher = default_http_fetch,
) -> list[ProductSyncResult]:
    resolved_cask_dir = cask_dir if cask_dir is not None else formula_dir.parent / "Casks"
    results: list[ProductSyncResult] = []
    pending_writes: list[tuple[Path, str]] = []

    # Phase 1: fetch, validate, and render every requested product in memory before
    # mutating any file on disk so a failure on one product cannot leave partial writes.
    for product in products:
        if product == "img":
            kind = "formula"
            target_path = formula_dir / "img.rb"
            rel_path = "Formula/img.rb"
            version, channel, rendered, skip_reason = fetch_img_formula(api_base, fetcher)
        elif product == "trendpublish":
            kind = "formula"
            target_path = formula_dir / "trendpublish.rb"
            rel_path = "Formula/trendpublish.rb"
            version, channel, rendered, skip_reason = fetch_trendpublish_formula(api_base, fetcher)
        elif product == "memvault":
            kind = "formula"
            target_path = formula_dir / "memvault.rb"
            rel_path = "Formula/memvault.rb"
            version, channel, rendered, skip_reason = fetch_memvault_formula(
                github_api_base, fetcher, repo=memvault_repo, github_token=github_token
            )
        elif product == "img-cask":
            kind = "cask"
            target_path = resolved_cask_dir / "img.rb"
            rel_path = "Casks/img.rb"
            version, channel, rendered, skip_reason = fetch_img_cask(api_base, fetcher)
        elif product == "shima":
            kind = "cask"
            target_path = resolved_cask_dir / "shima.rb"
            rel_path = "Casks/shima.rb"
            version, channel, rendered, skip_reason = fetch_shima_cask(api_base, fetcher)
        else:
            raise SyncError(f"Unknown product: {product}")

        if rendered is None:
            results.append(
                ProductSyncResult(
                    product=product,
                    status="skipped_not_found",
                    formula_path=str(target_path),
                    reason=skip_reason,
                    kind=kind,
                )
            )
            continue

        existing = target_path.read_text(encoding="utf-8") if target_path.exists() else None
        if existing == rendered:
            results.append(
                ProductSyncResult(
                    product=product,
                    status="unchanged",
                    version=version,
                    channel=channel,
                    formula_path=str(target_path),
                    kind=kind,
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
                    formula_path=str(target_path),
                    reason=f"{rel_path} differs from upstream {product} v{version} ({channel})",
                    diff=diff,
                    kind=kind,
                )
            )
            continue

        status_label = "created" if existing is None else "updated"
        if mode == "apply":
            pending_writes.append((target_path, rendered))

        results.append(
            ProductSyncResult(
                product=product,
                status=status_label,
                version=version,
                channel=channel,
                formula_path=str(target_path),
                diff=diff,
                kind=kind,
            )
        )

    # Phase 2: atomically apply all validated writes (never create directories in check/dry-run).
    if mode == "apply" and pending_writes:
        for target_path, rendered in pending_writes:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            _write_atomic(target_path, rendered)

    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Sync and drift-check BecomeOPC Homebrew formulae and casks from release metadata."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Write updated formulae/casks to Formula/ and Casks/ (default).",
    )
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview formula/cask diffs without writing files.",
    )
    mode_group.add_argument(
        "--check",
        action="store_true",
        help="Verify formulae/casks match upstream metadata; exit non-zero on drift.",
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
        "--cask-dir",
        default="Casks",
        help="Directory containing Homebrew casks (default: Casks).",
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
    products = list(dict.fromkeys(p.strip() for p in args.only.split(",") if p.strip()))
    if not products:
        print("error: --only must specify at least one product", file=sys.stderr)
        return 2
    unknown = [p for p in products if p not in ALL_PRODUCTS]
    if unknown:
        print(f"error: unknown products: {', '.join(unknown)}", file=sys.stderr)
        return 2

    github_token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or None

    try:
        results = sync_formulae(
            formula_dir=Path(args.formula_dir),
            cask_dir=Path(args.cask_dir),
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
