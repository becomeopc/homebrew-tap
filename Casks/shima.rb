cask "shima" do
  version "0.4.1"
  sha256 "376c0aa397763b017fc52b4e003138673486aa3f169a12183a2c840ca8fcbd10"

  url "https://downloads.becomeopc.com/shima/v#{version}/Shima-macos-universal.zip"
  name "Shima"
  desc "Menu-bar OTP and login-link extractor"
  homepage "https://becomeopc.com/shima"

  auto_updates true
  depends_on macos: :ventura

  app "Shima.app"

  uninstall launchctl: "dev.liyown.shima",
            quit:      "dev.liyown.shima"

  zap trash: [
    "~/Library/Application Support/shima",
    "~/Library/Caches/dev.liyown.shima",
    "~/Library/LaunchAgents/dev.liyown.shima.plist",
    "~/Library/Preferences/dev.liyown.shima.plist",
    "~/Library/Saved Application State/dev.liyown.shima.savedState",
    "~/Library/WebKit/dev.liyown.shima",
  ]
end
