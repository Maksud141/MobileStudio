package org.appdevforall.codeonthego.assets

import android.content.Context
import org.appdevforall.codeonthego.utils.Environment
import org.json.JSONObject
import org.slf4j.LoggerFactory
import java.io.File
import java.nio.file.Files

/**
 * MobileStudio Play36: at targetSdk 29+ Android forbids exec()/dlopen of
 * files in writable app storage (W^X), so the extracted Termux/SDK prefix
 * cannot run as-is in the Play variant. CI repackages every arm64 ELF from
 * the toolchain archives as a jniLibs lib*.so (scripts/prepare_play_jnilibs.py);
 * the installer extracts those to nativeLibraryDir (read-only, exec allowed).
 * This phase replaces each extracted prefix file with a symlink to its
 * nativeLibraryDir counterpart, per the play36-native-map.json asset.
 *
 * No-op below targetSdk 29 (GitHub variant) and when the map asset is absent.
 * Idempotent: links already pointing at the right lib are left alone, so it
 * is safe to run after every (re)install of the assets.
 */
object Play36NativeLinker {
	private const val MAP_ASSET = "play36-native-map.json"
	private val logger = LoggerFactory.getLogger(Play36NativeLinker::class.java)

	/**
	 * Returns the number of links created or repaired.
	 *
	 * [targetPrefix] restricts linking to map targets under that prefix. The
	 * pre-second-stage call from TerminalInstaller MUST pass "usr/": the other
	 * installer jobs (SDK, Gradle) extract in parallel, and linking their
	 * targets (e.g. home/android-sdk/build-tools/36.0.0/aapt) mid-extraction
	 * races the extractor -- fix 5 died exactly there. The full, unscoped
	 * pass runs after all installer jobs join.
	 */
	fun linkNativeExecutables(
		context: Context,
		targetPrefix: String? = null,
	): Int =
		// MobileStudio: linking is best-effort; never crash launch/setup.
		runCatching { linkNativeExecutablesInternal(context, targetPrefix) }
			.onFailure { logger.error("Play36 native linking failed; continuing", it) }
			.getOrDefault(0)

	private fun linkNativeExecutablesInternal(
		context: Context,
		targetPrefix: String?,
	): Int {
		if (context.applicationInfo.targetSdkVersion < 29) return 0
		val nativeLibDir = context.applicationInfo.nativeLibraryDir ?: return 0
		val mapJson =
			runCatching {
				context.assets.open(MAP_ASSET).bufferedReader().use { it.readText() }
			}.getOrNull() ?: run {
				logger.warn("Play36: {} not in assets, skipping native linking", MAP_ASSET)
				return 0
			}

		val links = JSONObject(mapJson).optJSONArray("links") ?: return 0
		val root = File(Environment.DEFAULT_ROOT)
		var linked = 0
		var missingLib = 0
		for (i in 0 until links.length()) {
			val entry = links.optJSONObject(i) ?: continue
			val target = entry.optString("target")
			val lib = entry.optString("lib")
			if (target.isEmpty() || lib.isEmpty()) continue
			if (targetPrefix != null && !target.startsWith(targetPrefix)) continue
			val libFile = File(nativeLibDir, lib)
			if (!libFile.isFile) {
				missingLib++
				continue
			}
			val linkFile = File(root, target)
			val linkPath = linkFile.toPath()
			val desired = libFile.toPath()
			if (Files.isSymbolicLink(linkPath) &&
				runCatching { Files.readSymbolicLink(linkPath) }.getOrNull() == desired
			) {
				continue
			}
			runCatching {
				linkFile.parentFile?.mkdirs()
				if (Files.isDirectory(linkPath, java.nio.file.LinkOption.NOFOLLOW_LINKS)) {
					AssetsInstallationHelper.deleteTreeWithoutFollowingLinks(linkPath)
				} else {
					Files.deleteIfExists(linkPath)
				}
				Files.createSymbolicLink(linkPath, desired)
				linked++
			}.onFailure { logger.warn("Play36: cannot link {} -> {}", target, lib, it) }
		}
		logger.info(
			"Play36: {} native links created/repaired, {} libs missing",
			linked,
			missingLib,
		)
		return linked
	}
}
