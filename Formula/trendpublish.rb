class Trendpublish < Formula
  desc "Self-hosted content generation and multi-channel publishing CLI"
  homepage "https://becomeopc.com/trendpublish"
  url "https://downloads.becomeopc.com/trendpublish/v4.0.0-beta.5/trendpublish-bundle.tar.gz"
  version "4.0.0-beta.5"
  sha256 "cf018ba6ef7a231440fbfcde67f6786706eca7955e6deaa8a7f378914350ba99"
  license "MIT"

  depends_on "node@24"

  def install
    node = Formula["node@24"]
    ENV.prepend_path "PATH", node.opt_bin

    (libexec/"lib").mkpath
    system node.opt_bin/"npm", "install",
           "--global",
           "--prefix=#{libexec}",
           "--no-fund",
           "--no-audit",
           cached_download

    prebuilds = libexec/"lib/node_modules/@becomeopc/trendpublish/node_modules/better-sqlite3/prebuilds"
    if prebuilds.exist?
      arch = Hardware::CPU.arm? ? "arm64" : "x64"
      keep = OS.mac? ? ["darwin-#{arch}.node"] : ["linux-#{arch}.node", "linuxmusl-#{arch}.node"]
      prebuilds.glob("*.node").each do |file|
        file.unlink unless keep.include?(file.basename.to_s)
      end
    end

    (bin/"trendpublish").write_env_script(
      libexec/"bin/trendpublish",
      PATH: "#{node.opt_bin}:$PATH",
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
    assert_match "TrendPublish", shell_output("#{bin}/trendpublish help")
    node_bin = Formula["node@24"].opt_bin/"node"
    pkg_dir = libexec/"lib/node_modules/@becomeopc/trendpublish"
    system node_bin, "-e",
           "import { createRequire } from 'node:module';" \
           "const r = createRequire('#{pkg_dir}/package.json');" \
           "const Database = r('better-sqlite3');" \
           "const db = new Database(':memory:');" \
           "db.prepare('SELECT 1').get();" \
           "db.close();" \
           "r('sharp');"
  end
end
