cask "img" do
  arch arm: "arm64", intel: "x86_64"

  version "0.5.1"
  sha256 arm:   "a1b9bda609a87a0cc55cfe50e6d34d13b3bb60c4917c2b7838b21ab70458d29e",
         intel: "6aee89be6b41aa0fc696026f4b1692052c3e8fd1d9c6cf93d2e55edb7fe8f9e7"

  url "https://downloads.becomeopc.com/img/v#{version}/img-desktop_#{version}_macos_#{arch}.zip"
  name "img"
  desc "Native image workspace, gallery manager, and local processor"
  homepage "https://becomeopc.com/img"

  auto_updates true
  depends_on macos: :ventura

  app "Img.app"

  uninstall quit: "dev.img.desktop"

  zap trash: [
    "~/Library/Application Support/aperture",
    "~/Library/Application Support/img",
    "~/Library/Caches/img",
    "~/Library/Preferences/dev.img.desktop.plist",
    "~/Library/Saved Application State/dev.img.desktop.savedState",
  ]
end
