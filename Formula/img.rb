class Img < Formula
  desc "Native image hosting, gallery management, and local processing CLI"
  homepage "https://becomeopc.com/img"
  version "0.5.1"

  on_macos do
    on_arm do
      url "https://downloads.becomeopc.com/img/v0.5.1/img_darwin_arm64.tar.gz"
      sha256 "a9754a6d2cafe98deb0c6121e038e086cd48a58272c56eeb1dcb1489adc78c6d"
    end
    on_intel do
      url "https://downloads.becomeopc.com/img/v0.5.1/img_darwin_amd64.tar.gz"
      sha256 "b86f4aae4bc1e209bcb554cfd9dfb794d5decba988cfaf159d1cf7492f4dedc8"
    end
  end

  on_linux do
    on_arm do
      url "https://downloads.becomeopc.com/img/v0.5.1/img_linux_arm64.tar.gz"
      sha256 "8fedbba2fd99adeca138772282cc3eaa2a4a691557be7d0f8c0a384e2217f1eb"
    end
    on_intel do
      url "https://downloads.becomeopc.com/img/v0.5.1/img_linux_amd64.tar.gz"
      sha256 "9a8f890bbce4755427782219d531096c77ed1bef6d86a00f2387a221a3d27f49"
    end
  end

  def install
    bin.install "img"
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/img version")
  end
end
