// MobileStudio Play Asset Delivery pack: the on-device toolchain assets
// (Android SDK, Gradle distribution, Termux bootstrap, local Maven repo,
// documentation database, templates), brotli-compressed exactly as the
// single-file release APK bundles them under assets/release/.
//
// Install-time delivery: Play downloads the pack with the app and merges
// its assets into the app asset space, so BundledAssetsInstaller reads
// them through AssetManager with no runtime code change. This keeps the
// executable toolchain delivered by Google Play itself instead of being
// downloaded from a third-party host after install.
//
// The asset files are NOT committed (hundreds of MB); CI populates
// src/main/assets/ from assets/release/common + assets/release/v8 before
// running :app:bundleV8Play (see mobilestudio-play-build.yml).
plugins {
	id("com.android.asset-pack")
}

assetPack {
	packName = "toolchain"
	dynamicDelivery {
		deliveryType = "install-time"
	}
}
