cask "shima" do
  version "0.4.2"
  sha256 "b6de20373970a4ee8d8917214e4947fe3e811dde290aefe1b5b1fd2d2661778c"

  url "https://becomeopc.com/dl/shima/v#{version}/Shima-macos-universal.zip"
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
