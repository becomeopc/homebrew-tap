#!/usr/bin/env python3
"""Fixture and mock HTTP tests for scripts/sync_formulae.py."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import sync_formulae as sf  # noqa: E402


IMG_LATEST_FIXTURE = {
    "product": {
        "slug": "img",
        "name": "img",
        "description": "Native image workspace and CLI.",
        "default_channel": "stable",
    },
    "release": {
        "version": "0.5.0",
        "channel": "stable",
        "notes": "Unified release",
        "published_at": "2026-12-13T08:00:00.000Z",
    },
    "artifacts": [
        # Desktop installers must be ignored by the Homebrew CLI formula
        {
            "filename": "img-desktop_0.5.0_macos_arm64.dmg",
            "role": "binary",
            "os": "darwin",
            "arch": "arm64",
            "format": "dmg",
            "sha256": "a" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img-desktop_0.5.0_macos_arm64.dmg",
        },
        {
            "filename": "img-desktop_0.5.0_windows_x86_64.exe",
            "role": "binary",
            "os": "windows",
            "arch": "amd64",
            "format": "exe",
            "sha256": "b" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img-desktop_0.5.0_windows_x86_64.exe",
        },
        {
            "filename": "img-desktop_0.5.0_linux_x86_64.deb",
            "role": "binary",
            "os": "linux",
            "arch": "amd64",
            "format": "deb",
            "sha256": "c" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img-desktop_0.5.0_linux_x86_64.deb",
        },
        # Standalone CLI archives
        {
            "filename": "img_darwin_arm64.tar.gz",
            "role": "binary",
            "os": "darwin",
            "arch": "arm64",
            "format": "tar.gz",
            "sha256": "1" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img_darwin_arm64.tar.gz",
        },
        {
            "filename": "img_darwin_amd64.tar.gz",
            "role": "binary",
            "os": "darwin",
            "arch": "amd64",
            "format": "tar.gz",
            "sha256": "2" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img_darwin_amd64.tar.gz",
        },
        {
            "filename": "img_linux_arm64.tar.gz",
            "role": "binary",
            "os": "linux",
            "arch": "arm64",
            "format": "tar.gz",
            "sha256": "3" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img_linux_arm64.tar.gz",
        },
        {
            "filename": "img_linux_amd64.tar.gz",
            "role": "binary",
            "os": "linux",
            "arch": "amd64",
            "format": "tar.gz",
            "sha256": "4" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img_linux_amd64.tar.gz",
        },
        {
            "filename": "img_windows_amd64.zip",
            "role": "binary",
            "os": "windows",
            "arch": "amd64",
            "format": "zip",
            "sha256": "5" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img_windows_amd64.zip",
        },
        {
            "filename": "update.json",
            "role": "pointer",
            "os": None,
            "arch": None,
            "format": "json",
            "sha256": "9" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/update.json",
        },
    ],
}

TRENDPUBLISH_NEXT_FIXTURE = {
    "product": {"slug": "trendpublish", "name": "TrendPublish", "default_channel": "stable"},
    "release": {"version": "4.0.0-beta.5", "channel": "next", "published_at": "2026-12-13T08:00:00Z"},
    "artifacts": [
        {
            "filename": "trendpublish-extension-chrome.zip",
            "role": "binary",
            "format": "zip",
            "sha256": "d" * 64,
            "cdn_url": "https://downloads.becomeopc.com/trendpublish/v4.0.0-beta.5/trendpublish-extension-chrome.zip",
        },
        {
            "filename": "trendpublish-4.0.0-beta.5.tgz",
            "role": "binary",
            "format": "tgz",
            "sha256": "e" * 64,
            "cdn_url": "https://downloads.becomeopc.com/trendpublish/v4.0.0-beta.5/trendpublish-4.0.0-beta.5.tgz",
        },
    ],
}

TRENDPUBLISH_STABLE_FIXTURE = {
    "product": {"slug": "trendpublish", "name": "TrendPublish", "default_channel": "stable"},
    "release": {"version": "4.0.0", "channel": "stable", "published_at": "2026-12-20T08:00:00Z"},
    "artifacts": [
        {
            "filename": "trendpublish-4.0.0.tgz",
            "role": "binary",
            "format": "tgz",
            "sha256": "f" * 64,
            "cdn_url": "https://downloads.becomeopc.com/trendpublish/v4.0.0/trendpublish-4.0.0.tgz",
        },
    ],
}

MEMVAULT_V010_FIXTURE = {
    "tag_name": "v0.1.0",
    "draft": False,
    "prerelease": False,
    "assets": [
        {
            "name": "memvault_0.1.0_darwin_arm64.tar.gz",
            "browser_download_url": "https://github.com/liyown/memvault/releases/download/v0.1.0/memvault_0.1.0_darwin_arm64.tar.gz",
            "digest": "sha256:8338784abdc5b4a38d587b68f088c4c37c2979d37798b266f772485d8e11546b",
        },
        {
            "name": "memvault_0.1.0_darwin_amd64.tar.gz",
            "browser_download_url": "https://github.com/liyown/memvault/releases/download/v0.1.0/memvault_0.1.0_darwin_amd64.tar.gz",
            "digest": "sha256:455d9c410fba02867fec98e0d11ecb3ccdd76c5196af76660e4533a390562fce",
        },
        {
            "name": "memvault_0.1.0_linux_arm64.tar.gz",
            "browser_download_url": "https://github.com/liyown/memvault/releases/download/v0.1.0/memvault_0.1.0_linux_arm64.tar.gz",
            "digest": "sha256:fa7d6d1a9eecaaeede666c08e1ce000f4ee885a5ef32406c5ad623c76ebe2874",
        },
        {
            "name": "memvault_0.1.0_linux_amd64.tar.gz",
            "browser_download_url": "https://github.com/liyown/memvault/releases/download/v0.1.0/memvault_0.1.0_linux_amd64.tar.gz",
            "digest": "sha256:a7ae2ffad05fea46e884034e114a4c4bd3bfb7b713291bcb677481fa864fef0f",
        },
    ],
}

SHIMA_LATEST_FIXTURE = {
    "product": {
        "slug": "shima",
        "name": "Shima",
        "description": "Menu-bar OTP and login-link extractor for macOS and Windows.",
        "default_channel": "stable",
    },
    "release": {
        "version": "0.4.1",
        "channel": "stable",
        "published_at": "2026-12-09T06:43:51.081Z",
    },
    "artifacts": [
        {
            "filename": "Shima-macos-universal.dmg",
            "role": "binary",
            "os": "darwin",
            "arch": "universal",
            "format": "dmg",
            "sha256": "1" * 64,
            "cdn_url": "https://downloads.becomeopc.com/shima/v0.4.1/Shima-macos-universal.dmg",
        },
        {
            "filename": "Shima-macos-universal.zip",
            "role": "binary",
            "os": "darwin",
            "arch": "universal",
            "format": "zip",
            "sha256": "2" * 64,
            "cdn_url": "https://downloads.becomeopc.com/shima/v0.4.1/Shima-macos-universal.zip",
        },
        {
            "filename": "Shima-windows-amd64.zip",
            "role": "binary",
            "os": "windows",
            "arch": "amd64",
            "format": "zip",
            "sha256": "3" * 64,
            "cdn_url": "https://downloads.becomeopc.com/shima/v0.4.1/Shima-windows-amd64.zip",
        },
        {
            "filename": "update.json",
            "role": "pointer",
            "os": None,
            "arch": None,
            "format": "json",
            "sha256": "4" * 64,
            "cdn_url": "https://downloads.becomeopc.com/shima/v0.4.1/update.json",
        },
    ],
}

IMG_DESKTOP_LATEST_FIXTURE = {
    "product": {
        "slug": "img",
        "name": "Img",
        "description": "Native image workspace for macOS, Windows and Linux.",
        "default_channel": "stable",
    },
    "release": {
        "version": "0.5.1",
        "channel": "stable",
        "published_at": "2026-12-13T10:04:09.099Z",
    },
    "artifacts": [
        {
            "filename": "img-desktop_0.5.1_macos_arm64.dmg",
            "role": "binary",
            "os": "darwin",
            "arch": "arm64",
            "format": "dmg",
            "sha256": "a" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.1/img-desktop_0.5.1_macos_arm64.dmg",
        },
        {
            "filename": "img-desktop_0.5.1_macos_arm64.zip",
            "role": "binary",
            "os": "darwin",
            "arch": "arm64",
            "format": "zip",
            "sha256": "b" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.1/img-desktop_0.5.1_macos_arm64.zip",
        },
        {
            "filename": "img-desktop_0.5.1_macos_arm64.zip.sha256",
            "role": "binary",
            "os": "darwin",
            "arch": "arm64",
            "format": "sha256",
            "sha256": "c" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.1/img-desktop_0.5.1_macos_arm64.zip.sha256",
        },
        {
            "filename": "img-desktop_0.5.1_macos_x86_64.dmg",
            "role": "binary",
            "os": "darwin",
            "arch": "amd64",
            "format": "dmg",
            "sha256": "d" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.1/img-desktop_0.5.1_macos_x86_64.dmg",
        },
        {
            "filename": "img-desktop_0.5.1_macos_x86_64.zip",
            "role": "binary",
            "os": "darwin",
            "arch": "amd64",
            "format": "zip",
            "sha256": "e" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.1/img-desktop_0.5.1_macos_x86_64.zip",
        },
        {
            "filename": "img-desktop_0.5.1_windows_x86_64.zip",
            "role": "binary",
            "os": "windows",
            "arch": "amd64",
            "format": "zip",
            "sha256": "f" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.1/img-desktop_0.5.1_windows_x86_64.zip",
        },
        {
            "filename": "img_darwin_arm64.tar.gz",
            "role": "binary",
            "os": "darwin",
            "arch": "arm64",
            "format": "tar.gz",
            "sha256": "1" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.1/img_darwin_arm64.tar.gz",
        },
        {
            "filename": "img_darwin_amd64.tar.gz",
            "role": "binary",
            "os": "darwin",
            "arch": "amd64",
            "format": "tar.gz",
            "sha256": "2" * 64,
            "cdn_url": "https://downloads.becomeopc.com/img/v0.5.1/img_darwin_amd64.tar.gz",
        },
    ],
}


def start_mock_server(routes: dict[str, tuple[int, bytes]], requested_paths: list[str] | None = None):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if requested_paths is not None:
                requested_paths.append(self.path)
            status, body = routes.get(
                self.path,
                (404, json.dumps({"error": {"code": "not_found", "message": "not found"}}).encode()),
            )
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):  # noqa: A002
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_port}"


def json_bytes(obj) -> bytes:
    return json.dumps(obj).encode("utf-8")


class SyncFormulaeTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="tap-test-"))
        self.formula_dir = self.tmpdir / "Formula"
        self.cask_dir = self.tmpdir / "Casks"
        shutil.copytree(REPO_ROOT / "Formula", self.formula_dir)
        # Keep unit tests hermetic even after Formula/img.rb is published on main.
        (self.formula_dir / "img.rb").unlink(missing_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def assert_valid_ruby(self, path: Path):
        if not shutil.which("ruby"):
            self.skipTest("ruby not available")
        proc = subprocess.run(["ruby", "-c", str(path)], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, msg=f"ruby -c failed for {path}: {proc.stderr}")

    def test_img_multiplatform_and_trendpublish_next_and_memvault_noop(self):
        server, base = start_mock_server(
            {
                "/products/img/latest": (200, json_bytes(IMG_LATEST_FIXTURE)),
                "/products/trendpublish/latest?channel=next": (
                    200,
                    json_bytes(TRENDPUBLISH_NEXT_FIXTURE),
                ),
                "/repos/liyown/memvault/releases/latest": (200, json_bytes(MEMVAULT_V010_FIXTURE)),
            }
        )
        try:
            results = sf.sync_formulae(
                formula_dir=self.formula_dir,
                mode="apply",
                products=["img", "trendpublish", "memvault"],
                api_base=base,
                github_api_base=base,
            )
        finally:
            server.shutdown()
            server.server_close()

        by_product = {r.product: r for r in results}
        self.assertEqual(by_product["img"].status, "created")
        self.assertEqual(by_product["img"].version, "0.5.0")
        self.assertEqual(by_product["trendpublish"].status, "updated")
        self.assertEqual(by_product["trendpublish"].version, "4.0.0-beta.5")
        self.assertEqual(by_product["trendpublish"].channel, "next")
        # memvault v0.1.0 matches existing Formula/memvault.rb byte-for-byte
        self.assertEqual(by_product["memvault"].status, "unchanged")

        img_rb = (self.formula_dir / "img.rb").read_text(encoding="utf-8")
        self.assertIn('version "0.5.0"', img_rb)
        self.assertIn("on_macos do", img_rb)
        self.assertIn("on_linux do", img_rb)
        self.assertIn("on_arm do", img_rb)
        self.assertIn("on_intel do", img_rb)
        self.assertIn("https://becomeopc.com/dl/img/v0.5.0/img_darwin_arm64.tar.gz", img_rb)
        self.assertIn(f'sha256 "{"1" * 64}"', img_rb)
        self.assertIn(f'sha256 "{"4" * 64}"', img_rb)
        self.assertNotIn("img-desktop", img_rb)
        self.assertNotIn("windows", img_rb)

        tp_rb = (self.formula_dir / "trendpublish.rb").read_text(encoding="utf-8")
        self.assertIn('version "4.0.0-beta.5"', tp_rb)
        self.assertIn(
            'url "https://becomeopc.com/dl/trendpublish/v4.0.0-beta.5/trendpublish-4.0.0-beta.5.tgz"',
            tp_rb,
        )
        self.assertIn(f'sha256 "{"e" * 64}"', tp_rb)

        self.assertEqual(
            sf.format_commit_message(results),
            "chore(formula): update img to 0.5.0, trendpublish to 4.0.0-beta.5",
        )
        self.assert_valid_ruby(self.formula_dir / "img.rb")
        self.assert_valid_ruby(self.formula_dir / "trendpublish.rb")
        self.assert_valid_ruby(self.formula_dir / "memvault.rb")

    def test_platform_prefers_stable_when_both_stable_and_next_exist(self):
        img_next_fixture = {
            **IMG_DESKTOP_LATEST_FIXTURE,
            "release": {**IMG_DESKTOP_LATEST_FIXTURE["release"], "version": "0.6.0-beta.1", "channel": "next"},
            "artifacts": [
                {
                    **art,
                    "filename": art["filename"].replace("0.5.1", "0.6.0-beta.1"),
                    "cdn_url": art["cdn_url"].replace("0.5.1", "0.6.0-beta.1"),
                }
                for art in IMG_DESKTOP_LATEST_FIXTURE["artifacts"]
            ],
        }
        shima_next_fixture = {
            **SHIMA_LATEST_FIXTURE,
            "release": {**SHIMA_LATEST_FIXTURE["release"], "version": "0.5.0-beta.1", "channel": "next"},
            "artifacts": [
                {
                    **art,
                    "cdn_url": art["cdn_url"].replace("v0.4.1", "v0.5.0-beta.1"),
                }
                for art in SHIMA_LATEST_FIXTURE["artifacts"]
            ],
        }
        trendpublish_newer_next_fixture = {
            **TRENDPUBLISH_NEXT_FIXTURE,
            "release": {**TRENDPUBLISH_NEXT_FIXTURE["release"], "version": "4.1.0-beta.1", "channel": "next"},
            "artifacts": [
                {
                    "filename": "trendpublish-4.1.0-beta.1.tgz",
                    "role": "binary",
                    "format": "tgz",
                    "sha256": "9" * 64,
                    "cdn_url": "https://downloads.becomeopc.com/trendpublish/v4.1.0-beta.1/trendpublish-4.1.0-beta.1.tgz",
                },
            ],
        }

        requested_paths: list[str] = []
        server, base = start_mock_server(
            {
                "/products/img/latest": (200, json_bytes(IMG_DESKTOP_LATEST_FIXTURE)),
                "/products/img/latest?channel=next": (200, json_bytes(img_next_fixture)),
                "/products/trendpublish/latest": (200, json_bytes(TRENDPUBLISH_STABLE_FIXTURE)),
                "/products/trendpublish/latest?channel=next": (200, json_bytes(trendpublish_newer_next_fixture)),
                "/products/shima/latest": (200, json_bytes(SHIMA_LATEST_FIXTURE)),
                "/products/shima/latest?channel=next": (200, json_bytes(shima_next_fixture)),
            },
            requested_paths=requested_paths,
        )
        try:
            results = sf.sync_formulae(
                formula_dir=self.formula_dir,
                cask_dir=self.cask_dir,
                mode="apply",
                products=["img", "trendpublish", "img-cask", "shima"],
                api_base=base,
            )
        finally:
            server.shutdown()
            server.server_close()

        by_product = {r.product: r for r in results}
        self.assertEqual(by_product["img"].version, "0.5.1")
        self.assertEqual(by_product["img"].channel, "stable")
        self.assertEqual(by_product["trendpublish"].version, "4.0.0")
        self.assertEqual(by_product["trendpublish"].channel, "stable")
        self.assertEqual(by_product["img-cask"].version, "0.5.1")
        self.assertEqual(by_product["img-cask"].channel, "stable")
        self.assertEqual(by_product["shima"].version, "0.4.1")
        self.assertEqual(by_product["shima"].channel, "stable")

        # Must not query ?channel=next when stable returns HTTP 200
        self.assertEqual(
            [p for p in requested_paths if "channel=next" in p],
            [],
        )

        tp_rb = (self.formula_dir / "trendpublish.rb").read_text(encoding="utf-8")
        self.assertIn('version "4.0.0"', tp_rb)
        self.assertIn(f'sha256 "{"f" * 64}"', tp_rb)
        self.assertNotIn("beta", tp_rb)

        self.assert_valid_ruby(self.formula_dir / "img.rb")
        self.assert_valid_ruby(self.formula_dir / "trendpublish.rb")
        self.assert_valid_ruby(self.cask_dir / "img.rb")
        self.assert_valid_ruby(self.cask_dir / "shima.rb")

    def test_platform_falls_back_to_next_only_on_stable_404(self):
        img_next_fixture = {
            **IMG_DESKTOP_LATEST_FIXTURE,
            "release": {**IMG_DESKTOP_LATEST_FIXTURE["release"], "version": "0.6.0-beta.1", "channel": "next"},
            "artifacts": [
                {
                    **art,
                    "filename": art["filename"].replace("0.5.1", "0.6.0-beta.1"),
                    "cdn_url": art["cdn_url"].replace("0.5.1", "0.6.0-beta.1"),
                }
                for art in IMG_DESKTOP_LATEST_FIXTURE["artifacts"]
            ],
        }
        shima_next_fixture = {
            **SHIMA_LATEST_FIXTURE,
            "release": {**SHIMA_LATEST_FIXTURE["release"], "version": "0.5.0-beta.1", "channel": "next"},
            "artifacts": [
                {
                    **art,
                    "cdn_url": art["cdn_url"].replace("v0.4.1", "v0.5.0-beta.1"),
                }
                for art in SHIMA_LATEST_FIXTURE["artifacts"]
            ],
        }

        requested_paths: list[str] = []
        server, base = start_mock_server(
            {
                "/products/img/latest": (
                    404,
                    json_bytes({"error": {"code": "not_found", "message": "no stable channel"}}),
                ),
                "/products/img/latest?channel=next": (200, json_bytes(img_next_fixture)),
                "/products/trendpublish/latest": (
                    404,
                    json_bytes({"error": {"code": "not_found", "message": "no stable channel"}}),
                ),
                "/products/trendpublish/latest?channel=next": (200, json_bytes(TRENDPUBLISH_NEXT_FIXTURE)),
                "/products/shima/latest": (
                    404,
                    json_bytes({"error": {"code": "not_found", "message": "no stable channel"}}),
                ),
                "/products/shima/latest?channel=next": (200, json_bytes(shima_next_fixture)),
            },
            requested_paths=requested_paths,
        )
        try:
            results = sf.sync_formulae(
                formula_dir=self.formula_dir,
                cask_dir=self.cask_dir,
                mode="apply",
                products=["img", "trendpublish", "img-cask", "shima"],
                api_base=base,
            )
        finally:
            server.shutdown()
            server.server_close()

        by_product = {r.product: r for r in results}
        self.assertEqual(by_product["img"].version, "0.6.0-beta.1")
        self.assertEqual(by_product["img"].channel, "next")
        self.assertEqual(by_product["trendpublish"].version, "4.0.0-beta.5")
        self.assertEqual(by_product["trendpublish"].channel, "next")
        self.assertEqual(by_product["img-cask"].version, "0.6.0-beta.1")
        self.assertEqual(by_product["img-cask"].channel, "next")
        self.assertEqual(by_product["shima"].version, "0.5.0-beta.1")
        self.assertEqual(by_product["shima"].channel, "next")

        # Stable must be queried before next for every product
        self.assertEqual(
            requested_paths,
            [
                "/products/img/latest",
                "/products/img/latest?channel=next",
                "/products/trendpublish/latest",
                "/products/trendpublish/latest?channel=next",
                "/products/img/latest",
                "/products/img/latest?channel=next",
                "/products/shima/latest",
                "/products/shima/latest?channel=next",
            ],
        )

        self.assertIn('version "4.0.0-beta.5"', (self.formula_dir / "trendpublish.rb").read_text(encoding="utf-8"))
        self.assertIn('version "0.6.0-beta.1"', (self.formula_dir / "img.rb").read_text(encoding="utf-8"))
        self.assertIn('version "0.6.0-beta.1"', (self.cask_dir / "img.rb").read_text(encoding="utf-8"))
        self.assertIn('version "0.5.0-beta.1"', (self.cask_dir / "shima.rb").read_text(encoding="utf-8"))

        self.assert_valid_ruby(self.formula_dir / "img.rb")
        self.assert_valid_ruby(self.formula_dir / "trendpublish.rb")
        self.assert_valid_ruby(self.cask_dir / "img.rb")
        self.assert_valid_ruby(self.cask_dir / "shima.rb")

    def test_platform_non_404_error_on_stable_fails_without_next_fallback(self):
        requested_paths: list[str] = []
        server, base = start_mock_server(
            {
                "/products/trendpublish/latest": (500, b"upstream error"),
                "/products/trendpublish/latest?channel=next": (200, json_bytes(TRENDPUBLISH_NEXT_FIXTURE)),
                "/products/img/latest": (502, b"bad gateway"),
                "/products/img/latest?channel=next": (200, json_bytes(IMG_LATEST_FIXTURE)),
                "/products/shima/latest": (503, b"unavailable"),
                "/products/shima/latest?channel=next": (200, json_bytes(SHIMA_LATEST_FIXTURE)),
            },
            requested_paths=requested_paths,
        )
        try:
            for product, expected_status in (
                ("trendpublish", "HTTP 500"),
                ("img", "HTTP 502"),
                ("img-cask", "HTTP 502"),
                ("shima", "HTTP 503"),
            ):
                with self.assertRaises(sf.SyncError) as ctx:
                    sf.sync_formulae(
                        formula_dir=self.formula_dir,
                        cask_dir=self.cask_dir,
                        mode="apply",
                        products=[product],
                        api_base=base,
                    )
                self.assertIn(expected_status, str(ctx.exception))
            self.assertEqual([p for p in requested_paths if "channel=next" in p], [])
        finally:
            server.shutdown()
            server.server_close()

    def test_double_404_skips_cleanly_and_preserves_existing_formulae(self):
        original_tp = (self.formula_dir / "trendpublish.rb").read_text(encoding="utf-8")
        server, base = start_mock_server({})
        try:
            exit_code = sf.main(
                [
                    "--apply",
                    "--only",
                    "img,trendpublish",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                ]
            )
        finally:
            server.shutdown()
            server.server_close()

        self.assertEqual(exit_code, 0)
        self.assertFalse((self.formula_dir / "img.rb").exists())
        self.assertEqual((self.formula_dir / "trendpublish.rb").read_text(encoding="utf-8"), original_tp)

    def test_dry_run_does_not_modify_files_and_check_detects_drift(self):
        server, base = start_mock_server(
            {
                "/products/img/latest": (200, json_bytes(IMG_LATEST_FIXTURE)),
                "/products/trendpublish/latest?channel=next": (
                    200,
                    json_bytes(TRENDPUBLISH_NEXT_FIXTURE),
                ),
            }
        )
        try:
            # Dry-run leaves Formula/img.rb absent
            rc_dry = sf.main(
                [
                    "--dry-run",
                    "--only",
                    "img,trendpublish",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                ]
            )
            self.assertEqual(rc_dry, 0)
            self.assertFalse((self.formula_dir / "img.rb").exists())

            # --check fails red when drift exists
            rc_check_fail = sf.main(
                [
                    "--check",
                    "--only",
                    "img,trendpublish",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                ]
            )
            self.assertEqual(rc_check_fail, 1)

            # After --apply, --check passes green
            rc_apply = sf.main(
                [
                    "--apply",
                    "--only",
                    "img,trendpublish",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                ]
            )
            self.assertEqual(rc_apply, 0)

            rc_check_ok = sf.main(
                [
                    "--check",
                    "--only",
                    "img,trendpublish",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                ]
            )
            self.assertEqual(rc_check_ok, 0)

            # Tampering sha256 triggers drift failure
            img_path = self.formula_dir / "img.rb"
            img_path.write_text(img_path.read_text(encoding="utf-8").replace("1" * 64, "0" * 64), encoding="utf-8")
            rc_check_tampered = sf.main(
                [
                    "--check",
                    "--only",
                    "img",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                ]
            )
            self.assertEqual(rc_check_tampered, 1)
        finally:
            server.shutdown()
            server.server_close()

    def test_memvault_sha256sums_fallback(self):
        v020 = {
            "tag_name": "v0.2.0",
            "draft": False,
            "prerelease": False,
            "assets": [
                {
                    "name": "memvault_0.2.0_darwin_arm64.tar.gz",
                    "browser_download_url": "https://github.com/liyown/memvault/releases/download/v0.2.0/memvault_0.2.0_darwin_arm64.tar.gz",
                },
                {
                    "name": "memvault_0.2.0_darwin_amd64.tar.gz",
                    "browser_download_url": "https://github.com/liyown/memvault/releases/download/v0.2.0/memvault_0.2.0_darwin_amd64.tar.gz",
                },
                {
                    "name": "memvault_0.2.0_linux_arm64.tar.gz",
                    "browser_download_url": "https://github.com/liyown/memvault/releases/download/v0.2.0/memvault_0.2.0_linux_arm64.tar.gz",
                },
                {
                    "name": "memvault_0.2.0_linux_amd64.tar.gz",
                    "browser_download_url": "https://github.com/liyown/memvault/releases/download/v0.2.0/memvault_0.2.0_linux_amd64.tar.gz",
                },
                {
                    "name": "SHA256SUMS",
                    "browser_download_url": "https://github.com/liyown/memvault/releases/download/v0.2.0/SHA256SUMS",
                },
            ],
        }
        sums_body = "\n".join(
            [
                f"{'a' * 64}  memvault_0.2.0_darwin_arm64.tar.gz",
                f"{'b' * 64}  memvault_0.2.0_darwin_amd64.tar.gz",
                f"{'c' * 64}  memvault_0.2.0_linux_arm64.tar.gz",
                f"{'d' * 64}  memvault_0.2.0_linux_amd64.tar.gz",
            ]
        ).encode("utf-8")

        def custom_fetcher(url: str, headers: dict[str, str]) -> sf.HttpResult:
            if url.endswith("/repos/liyown/memvault/releases/latest"):
                return sf.HttpResult(200, json_bytes(v020), url)
            if url.endswith("/SHA256SUMS"):
                return sf.HttpResult(200, sums_body, url)
            return sf.HttpResult(404, b"", url)

        results = sf.sync_formulae(
            formula_dir=self.formula_dir,
            mode="apply",
            products=["memvault"],
            fetcher=custom_fetcher,
        )
        self.assertEqual(results[0].status, "updated")
        self.assertEqual(results[0].version, "0.2.0")
        mv_rb = (self.formula_dir / "memvault.rb").read_text(encoding="utf-8")
        self.assertIn('version "0.2.0"', mv_rb)
        self.assertIn(f'sha256 "{"a" * 64}"', mv_rb)
        self.assert_valid_ruby(self.formula_dir / "memvault.rb")

    def test_check_returns_zero_when_upstream_returns_404(self):
        server, base = start_mock_server({})
        try:
            rc = sf.main(
                [
                    "--check",
                    "--only",
                    "img,trendpublish",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                ]
            )
            self.assertEqual(rc, 0)
        finally:
            server.shutdown()
            server.server_close()

    def test_memvault_skips_draft_prerelease_and_fails_on_rate_limit(self):
        draft_payload = {**MEMVAULT_V010_FIXTURE, "draft": True}
        pre_payload = {**MEMVAULT_V010_FIXTURE, "prerelease": True}

        for payload in (draft_payload, pre_payload):
            results = sf.sync_formulae(
                formula_dir=self.formula_dir,
                mode="apply",
                products=["memvault"],
                fetcher=lambda url, _h, p=payload: sf.HttpResult(200, json_bytes(p), url),
            )
            self.assertEqual(results[0].status, "skipped_not_found")

        with self.assertRaises(sf.SyncError) as ctx:
            sf.sync_formulae(
                formula_dir=self.formula_dir,
                mode="apply",
                products=["memvault"],
                fetcher=lambda url, _h: sf.HttpResult(403, b'{"message":"API rate limit exceeded"}', url),
            )
        self.assertIn("HTTP 403", str(ctx.exception))

    def test_security_validation_rejects_unsafe_metadata(self):
        with self.assertRaises(sf.SyncError):
            sf.validate_sha256("not-a-sha", "test")
        with self.assertRaises(sf.SyncError):
            sf.validate_https_url("http://downloads.becomeopc.com/img.tar.gz", "test")
        with self.assertRaises(sf.SyncError):
            sf.validate_https_url('https://downloads.becomeopc.com/#{`id`}.tar.gz', "test")
        with self.assertRaises(sf.SyncError):
            sf.validate_https_url(
                "https://evil.example/img.tar.gz",
                "test",
                allowed_hosts=sf.PLATFORM_CDN_ALLOWED_HOSTS,
            )
        with self.assertRaises(sf.SyncError):
            sf.validate_https_url("https://user:pass@downloads.becomeopc.com/img.tar.gz", "test")
        with self.assertRaises(sf.SyncError):
            sf.validate_https_url("https://downloads.becomeopc.com/img.tar.gz#frag", "test")
        with self.assertRaises(sf.SyncError):
            sf.validate_version('1.0.0"; system("id") #', "test")
        with self.assertRaises(sf.SyncError):
            sf.validate_https_url(
                "https://downloads.becomeopc.com:8443/img.tar.gz",
                "test",
                allowed_hosts=sf.PLATFORM_CDN_ALLOWED_HOSTS,
            )
        with self.assertRaises(sf.SyncError):
            sf.validate_https_url(
                "https://downloads.becomeopc.com/\u202eimg.tar.gz",
                "test",
                allowed_hosts=sf.PLATFORM_CDN_ALLOWED_HOSTS,
            )
        with self.assertRaises(sf.SyncError):
            sf.verify_url_matches_filename(
                "https://downloads.becomeopc.com/img/v0.5.0/other.tar.gz",
                "img_darwin_arm64.tar.gz",
                "test",
            )

    def test_strict_redirect_handler_rejects_downgrade_and_host_escape(self):
        handler = sf._StrictRedirectHandler(
            initial_scheme="https",
            initial_netloc="github.com",
            allowed_hosts=sf.GITHUB_RELEASE_ALLOWED_HOSTS,
        )
        req = sf.urllib.request.Request(
            "https://github.com/liyown/memvault/releases/download/v0.1.0/SHA256SUMS",
            headers={"Authorization": "Bearer secret-token"},
        )
        # Allowlisted cross-host HTTPS redirect succeeds and strips Authorization
        redirected = handler.redirect_request(
            req,
            None,
            302,
            "Found",
            {},
            "https://objects.githubusercontent.com/some/blob",
        )
        self.assertIsNotNone(redirected)
        self.assertNotIn("Authorization", redirected.headers)
        self.assertNotIn("Authorization", redirected.unredirected_hdrs)

        # HTTPS -> HTTP downgrade rejected
        with self.assertRaises(sf.SyncError):
            handler.redirect_request(
                req,
                None,
                302,
                "Found",
                {},
                "http://objects.githubusercontent.com/some/blob",
            )

        # Off-allowlist host rejected
        with self.assertRaises(sf.SyncError):
            handler.redirect_request(
                req,
                None,
                302,
                "Found",
                {},
                "https://evil.example/SHA256SUMS",
            )

    def test_img_excludes_tauri_updater_tarballs_and_rejects_partial_macos(self):
        with_updater = {
            **IMG_LATEST_FIXTURE,
            "artifacts": [
                *IMG_LATEST_FIXTURE["artifacts"],
                {
                    "filename": "img_0.5.0_aarch64.app.tar.gz",
                    "role": "binary",
                    "os": "darwin",
                    "arch": "arm64",
                    "format": "tar.gz",
                    "sha256": "7" * 64,
                    "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img_0.5.0_aarch64.app.tar.gz",
                },
                {
                    "filename": "img_0.5.0_amd64.AppImage.tar.gz",
                    "role": "binary",
                    "os": "linux",
                    "arch": "amd64",
                    "format": "tar.gz",
                    "sha256": "8" * 64,
                    "cdn_url": "https://downloads.becomeopc.com/img/v0.5.0/img_0.5.0_amd64.AppImage.tar.gz",
                },
            ],
        }
        version, targets = sf.select_img_cli_targets(with_updater)
        self.assertEqual(version, "0.5.0")
        self.assertEqual(
            targets[("darwin", "arm64")][0],
            "https://becomeopc.com/dl/img/v0.5.0/img_darwin_arm64.tar.gz",
        )
        self.assertEqual(
            targets[("linux", "amd64")][0],
            "https://becomeopc.com/dl/img/v0.5.0/img_linux_amd64.tar.gz",
        )

        # Missing darwin/amd64 must fail loudly rather than dropping Intel macOS
        partial = {
            **IMG_LATEST_FIXTURE,
            "artifacts": [
                a for a in IMG_LATEST_FIXTURE["artifacts"] if a["filename"] != "img_darwin_amd64.tar.gz"
            ],
        }
        with self.assertRaises(sf.SyncError) as ctx:
            sf.select_img_cli_targets(partial)
        self.assertIn("incomplete macOS CLI targets", str(ctx.exception))

    def test_apply_is_atomic_across_products_and_readonly_does_not_mkdir(self):
        # Partial failure: img succeeds, trendpublish returns 500 -> Formula/img.rb must NOT be created
        server, base = start_mock_server(
            {
                "/products/img/latest": (200, json_bytes(IMG_LATEST_FIXTURE)),
                "/products/trendpublish/latest?channel=next": (500, b"boom"),
            }
        )
        try:
            with self.assertRaises(sf.SyncError):
                sf.sync_formulae(
                    formula_dir=self.formula_dir,
                    mode="apply",
                    products=["img", "trendpublish"],
                    api_base=base,
                )
            self.assertFalse((self.formula_dir / "img.rb").exists())
        finally:
            server.shutdown()
            server.server_close()

        # Read-only modes must not create nonexistent formula directories
        missing_dir = self.tmpdir / "NonExistentFormulaDir"
        server2, base2 = start_mock_server({})
        try:
            self.assertEqual(
                sf.main(["--check", "--only", "img", "--api-base", base2, "--formula-dir", str(missing_dir)]),
                0,
            )
            self.assertFalse(missing_dir.exists())
            self.assertEqual(
                sf.main(["--dry-run", "--only", "img", "--api-base", base2, "--formula-dir", str(missing_dir)]),
                0,
            )
            self.assertFalse(missing_dir.exists())
        finally:
            server2.shutdown()
            server2.server_close()

    def test_trendpublish_ambiguous_tarballs_and_cli_only_validation(self):
        ambiguous = {
            **TRENDPUBLISH_NEXT_FIXTURE,
            "artifacts": [
                *TRENDPUBLISH_NEXT_FIXTURE["artifacts"],
                {
                    "filename": "trendpublish-helper-4.0.0-beta.5.tgz",
                    "role": "binary",
                    "format": "tgz",
                    "sha256": "9" * 64,
                    "cdn_url": "https://downloads.becomeopc.com/trendpublish/v4.0.0-beta.5/trendpublish-helper-4.0.0-beta.5.tgz",
                },
            ],
        }
        with self.assertRaises(sf.SyncError) as ctx:
            sf.select_trendpublish_bundle(ambiguous)
        self.assertIn("ambiguous bundle artifacts", str(ctx.exception))

        self.assertEqual(sf.main(["--check", "--only", ""]), 2)
        self.assertEqual(sf.main(["--check", "--only", "   ,  "]), 2)

        parsed = sf.parse_sha256sums(f"{'a' * 64} *./memvault_0.2.0_darwin_arm64.tar.gz\n")
        self.assertEqual(parsed["memvault_0.2.0_darwin_arm64.tar.gz"], "a" * 64)

    def test_shima_and_img_cask_generation_prefers_zip_and_validates_ruby(self):
        server, base = start_mock_server(
            {
                "/products/shima/latest": (200, json_bytes(SHIMA_LATEST_FIXTURE)),
                "/products/img/latest": (200, json_bytes(IMG_DESKTOP_LATEST_FIXTURE)),
            }
        )
        try:
            results = sf.sync_formulae(
                formula_dir=self.formula_dir,
                cask_dir=self.cask_dir,
                mode="apply",
                products=["img-cask", "shima"],
                api_base=base,
            )
        finally:
            server.shutdown()
            server.server_close()

        by_product = {r.product: r for r in results}
        self.assertEqual(by_product["img-cask"].status, "created")
        self.assertEqual(by_product["img-cask"].kind, "cask")
        self.assertEqual(by_product["img-cask"].version, "0.5.1")
        self.assertEqual(by_product["shima"].status, "created")
        self.assertEqual(by_product["shima"].kind, "cask")
        self.assertEqual(by_product["shima"].version, "0.4.1")

        shima_rb = (self.cask_dir / "shima.rb").read_text(encoding="utf-8")
        self.assertIn('cask "shima" do', shima_rb)
        self.assertIn('version "0.4.1"', shima_rb)
        self.assertIn(f'sha256 "{"2" * 64}"', shima_rb)
        self.assertIn('url "https://becomeopc.com/dl/shima/v#{version}/Shima-macos-universal.zip"', shima_rb)
        self.assertIn("auto_updates true", shima_rb)
        self.assertIn("depends_on macos: :ventura", shima_rb)
        self.assertIn('app "Shima.app"', shima_rb)
        self.assertIn('uninstall launchctl: "dev.liyown.shima",', shima_rb)
        self.assertIn('quit:      "dev.liyown.shima"', shima_rb)
        self.assertIn('"~/Library/Application Support/shima",', shima_rb)

        img_cask_rb = (self.cask_dir / "img.rb").read_text(encoding="utf-8")
        self.assertIn('cask "img" do', img_cask_rb)
        self.assertIn('arch arm: "arm64", intel: "x86_64"', img_cask_rb)
        self.assertIn('version "0.5.1"', img_cask_rb)
        self.assertIn(f'sha256 arm:   "{"b" * 64}",', img_cask_rb)
        self.assertIn(f'intel: "{"e" * 64}"', img_cask_rb)
        self.assertIn(
            'url "https://becomeopc.com/dl/img/v#{version}/img-desktop_#{version}_macos_#{arch}.zip"',
            img_cask_rb,
        )
        self.assertIn("auto_updates true", img_cask_rb)
        self.assertIn("depends_on macos: :ventura", img_cask_rb)
        self.assertIn('app "Img.app"', img_cask_rb)
        self.assertIn('uninstall quit: "dev.img.desktop"', img_cask_rb)
        self.assertIn('"~/Library/Application Support/aperture",', img_cask_rb)

        self.assertEqual(
            sf.format_commit_message(results),
            "chore(cask): update img to 0.5.1, shima to 0.4.1",
        )
        self.assert_valid_ruby(self.cask_dir / "shima.rb")
        self.assert_valid_ruby(self.cask_dir / "img.rb")

    def test_cask_dmg_fallback_and_mixed_commit_message_and_drift_check(self):
        shima_dmg_only = {
            **SHIMA_LATEST_FIXTURE,
            "artifacts": [a for a in SHIMA_LATEST_FIXTURE["artifacts"] if not a["filename"].endswith(".zip")],
        }
        server, base = start_mock_server(
            {
                "/products/shima/latest": (200, json_bytes(shima_dmg_only)),
                "/products/img/latest": (200, json_bytes(IMG_DESKTOP_LATEST_FIXTURE)),
            }
        )
        try:
            # --check fails before Casks/ exists and does not create Casks/
            rc_check_missing = sf.main(
                [
                    "--check",
                    "--only",
                    "img,img-cask,shima",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                    "--cask-dir",
                    str(self.cask_dir),
                ]
            )
            self.assertEqual(rc_check_missing, 1)
            self.assertFalse(self.cask_dir.exists())

            results = sf.sync_formulae(
                formula_dir=self.formula_dir,
                cask_dir=self.cask_dir,
                mode="apply",
                products=["img", "img-cask", "shima"],
                api_base=base,
            )
            self.assertEqual(
                sf.format_commit_message(results),
                "chore(tap): update img to 0.5.1, img cask to 0.5.1, shima cask to 0.4.1",
            )
            shima_rb = (self.cask_dir / "shima.rb").read_text(encoding="utf-8")
            self.assertIn("Shima-macos-universal.dmg", shima_rb)
            self.assertIn(f'sha256 "{"1" * 64}"', shima_rb)
            self.assert_valid_ruby(self.cask_dir / "shima.rb")

            # After --apply, --check passes green
            rc_check_ok = sf.main(
                [
                    "--check",
                    "--only",
                    "img,img-cask,shima",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                    "--cask-dir",
                    str(self.cask_dir),
                ]
            )
            self.assertEqual(rc_check_ok, 0)

            # Tampering cask sha256 triggers drift
            cask_path = self.cask_dir / "img.rb"
            cask_path.write_text(cask_path.read_text(encoding="utf-8").replace("b" * 64, "0" * 64), encoding="utf-8")
            rc_check_drift = sf.main(
                [
                    "--check",
                    "--only",
                    "img-cask",
                    "--api-base",
                    base,
                    "--formula-dir",
                    str(self.formula_dir),
                    "--cask-dir",
                    str(self.cask_dir),
                ]
            )
            self.assertEqual(rc_check_drift, 1)
        finally:
            server.shutdown()
            server.server_close()

    def test_cask_error_cases_and_atomic_rollback(self):
        # Missing intel desktop artifact fails loudly
        partial_img = {
            **IMG_DESKTOP_LATEST_FIXTURE,
            "artifacts": [a for a in IMG_DESKTOP_LATEST_FIXTURE["artifacts"] if "x86_64" not in a["filename"]],
        }
        with self.assertRaises(sf.SyncError) as ctx:
            sf.select_macos_cask_targets(
                partial_img, product_slug="img", product_label="img-cask", require_desktop_marker=True
            )
        self.assertIn("incomplete macOS cask targets", str(ctx.exception))

        # 404 skips cleanly without creating Casks/
        server404, base404 = start_mock_server({})
        try:
            rc = sf.main(
                [
                    "--apply",
                    "--only",
                    "img-cask,shima",
                    "--api-base",
                    base404,
                    "--formula-dir",
                    str(self.formula_dir),
                    "--cask-dir",
                    str(self.cask_dir),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertFalse(self.cask_dir.exists())
        finally:
            server404.shutdown()
            server404.server_close()

        # Partial failure: img-cask succeeds, shima 500 -> Casks/img.rb must NOT be created
        server500, base500 = start_mock_server(
            {
                "/products/img/latest": (200, json_bytes(IMG_DESKTOP_LATEST_FIXTURE)),
                "/products/shima/latest": (500, b"boom"),
            }
        )
        try:
            with self.assertRaises(sf.SyncError):
                sf.sync_formulae(
                    formula_dir=self.formula_dir,
                    cask_dir=self.cask_dir,
                    mode="apply",
                    products=["img-cask", "shima"],
                    api_base=base500,
                )
            self.assertFalse((self.cask_dir / "img.rb").exists())
        finally:
            server500.shutdown()
            server500.server_close()

        # Non-matching URL shapes fall back to on_arm / on_intel blocks cleanly
        rendered = sf.render_img_cask(
            "0.5.1",
            {
                "arm64": ("https://downloads.becomeopc.com/img/v0.5.1/apple-silicon/img-desktop.zip", "b" * 64),
                "amd64": ("https://downloads.becomeopc.com/img/v0.5.1/intel-x64/img-desktop.dmg", "e" * 64),
            },
        )
        self.assertIn("on_arm do", rendered)
        self.assertIn("on_intel do", rendered)
        tmp_rb = self.tmpdir / "fallback_img.rb"
        tmp_rb.write_text(rendered, encoding="utf-8")
        self.assert_valid_ruby(tmp_rb)

    def test_platform_download_url_pins_version_and_validates_host(self):
        # Mutable API download_url (`/latest/` or `/next/`) must be rewritten to immutable `/v<version>/`.
        url = sf.build_platform_download_url(
            {
                "cdn_url": "https://downloads.becomeopc.com/trendpublish/v4.0.0-beta.6/trendpublish-bundle.tar.gz",
                "download_url": "https://becomeopc.com/dl/trendpublish/next/trendpublish-bundle.tar.gz",
            },
            product_slug="trendpublish",
            version="4.0.0-beta.6",
            filename="trendpublish-bundle.tar.gz",
            label="trendpublish",
        )
        self.assertEqual(
            url,
            "https://becomeopc.com/dl/trendpublish/v4.0.0-beta.6/trendpublish-bundle.tar.gz",
        )

        # Untrusted download_url host must be rejected.
        with self.assertRaises(sf.SyncError):
            sf.build_platform_download_url(
                {
                    "cdn_url": "https://downloads.becomeopc.com/img/v0.5.1/img_darwin_arm64.tar.gz",
                    "download_url": "https://evil.example/dl/img/latest/img_darwin_arm64.tar.gz",
                },
                product_slug="img",
                version="0.5.1",
                filename="img_darwin_arm64.tar.gz",
                label="img",
            )


if __name__ == "__main__":
    unittest.main()
