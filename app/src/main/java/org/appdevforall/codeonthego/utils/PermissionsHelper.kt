package org.appdevforall.codeonthego.utils

import android.Manifest
import android.app.ActivityManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Environment
import android.provider.Settings
import androidx.annotation.RequiresApi
import androidx.core.app.ActivityCompat
import androidx.core.net.toUri
import com.itsaky.androidide.R
import org.appdevforall.codeonthego.models.OnboardingPermissionItem

/**
 * @author Akash Yadav
 */
object PermissionsHelper {
	enum class OverlayPermissionState {
		GRANTED,
		REQUESTABLE,
		UNSUPPORTED,
	}

	/**
	 * True only if [permission] is actually declared in the installed manifest.
	 * The Play variant strips restricted permissions (REQUEST_INSTALL_PACKAGES,
	 * MANAGE_EXTERNAL_STORAGE, SYSTEM_ALERT_WINDOW, ...) for Play policy, and
	 * several platform APIs throw SecurityException when called without the
	 * declaration (e.g. PackageManager.canRequestPackageInstalls). Every such
	 * call site must check this first and degrade gracefully.
	 */
	fun isPermissionDeclared(
		context: Context,
		permission: String,
	): Boolean =
		try {
			val info =
				if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
					context.packageManager.getPackageInfo(
						context.packageName,
						PackageManager.PackageInfoFlags.of(PackageManager.GET_PERMISSIONS.toLong()),
					)
				} else {
					@Suppress("DEPRECATION")
					context.packageManager.getPackageInfo(context.packageName, PackageManager.GET_PERMISSIONS)
				}
			info.requestedPermissions?.contains(permission) == true
		} catch (_: Exception) {
			false
		}

	fun canDrawOverlays(context: Context): Boolean =
		isPermissionDeclared(context, Manifest.permission.SYSTEM_ALERT_WINDOW) &&
			try {
				Settings.canDrawOverlays(context)
			} catch (_: SecurityException) {
				false
			}

	fun getOverlayPermissionState(context: Context): OverlayPermissionState {
		if (!isPermissionDeclared(context, Manifest.permission.SYSTEM_ALERT_WINDOW)) {
			return OverlayPermissionState.UNSUPPORTED
		}
		if (canDrawOverlays(context)) {
			return OverlayPermissionState.GRANTED
		}

		val activityManager = context.getSystemService(Context.ACTIVITY_SERVICE) as? ActivityManager
		val isLowRamAndModernAndroid = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && activityManager?.isLowRamDevice == true

		if (isLowRamAndModernAndroid) {
			return OverlayPermissionState.UNSUPPORTED
		}

		val intent =
			Intent(
				Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
				"package:${context.packageName}".toUri(),
			)
		val canResolveIntent = intent.resolveActivity(context.packageManager) != null

		return if (canResolveIntent) {
			OverlayPermissionState.REQUESTABLE
		} else {
			OverlayPermissionState.UNSUPPORTED
		}
	}

	fun getRequiredPermissions(context: Context): List<OnboardingPermissionItem> {
		val permissions = mutableListOf<OnboardingPermissionItem>()
		val overlayState = getOverlayPermissionState(context)
		val isOverlaySupported = overlayState != OverlayPermissionState.UNSUPPORTED

		if (isAtLeastT()) {
			permissions.add(
				OnboardingPermissionItem(
					Manifest.permission.POST_NOTIFICATIONS,
					R.string.permission_title_notifications,
					R.string.permission_desc_notifications,
					canPostNotifications(context),
				),
			)
		}

		permissions.add(
			OnboardingPermissionItem(
				Manifest.permission_group.STORAGE,
				R.string.permission_title_storage,
				R.string.permission_desc_storage,
				isStoragePermissionGranted(context),
				isOptional = !isPermissionDeclared(context, Manifest.permission.MANAGE_EXTERNAL_STORAGE),
			),
		)

		permissions.add(
			OnboardingPermissionItem(
				Manifest.permission.REQUEST_INSTALL_PACKAGES,
				R.string.permission_title_install_packages,
				R.string.permission_desc_install_packages,
				canRequestPackageInstalls(context),
				isOptional = !isPermissionDeclared(context, Manifest.permission.REQUEST_INSTALL_PACKAGES),
			),
		)

		permissions.add(
			OnboardingPermissionItem(
				Manifest.permission.SYSTEM_ALERT_WINDOW,
				R.string.permission_title_overlay_window,
				if (isOverlaySupported) R.string.permission_desc_overlay_window else R.string.permission_overlay_unsupported_hint,
				overlayState == OverlayPermissionState.GRANTED,
				isOptional = !isOverlaySupported || !isPermissionDeclared(context, Manifest.permission.SYSTEM_ALERT_WINDOW),
				isSupportedOnDevice = isOverlaySupported,
			),
		)

		return permissions
	}

	@RequiresApi(Build.VERSION_CODES.TIRAMISU)
	fun canPostNotifications(context: Context) = isPermissionGranted(context, Manifest.permission.POST_NOTIFICATIONS)

	fun areAllPermissionsGranted(context: Context): Boolean = getRequiredPermissions(context).all { it.isOptional || it.isGranted }

	fun isStoragePermissionGranted(context: Context): Boolean {
		if (isAtLeastR()) {
			// Play variant: MANAGE_EXTERNAL_STORAGE not declared; scoped
			// storage applies and onboarding must not block on it.
			if (!isPermissionDeclared(context, Manifest.permission.MANAGE_EXTERNAL_STORAGE)) {
				return true
			}
			return try {
				Environment.isExternalStorageManager()
			} catch (_: SecurityException) {
				false
			}
		}

		return checkSelfPermission(
			context,
			Manifest.permission.READ_EXTERNAL_STORAGE,
		) &&
			checkSelfPermission(
				context,
				Manifest.permission.WRITE_EXTERNAL_STORAGE,
			)
	}

	fun canRequestPackageInstalls(context: Context): Boolean =
		isPermissionDeclared(context, Manifest.permission.REQUEST_INSTALL_PACKAGES) &&
			try {
				context.packageManager.canRequestPackageInstalls()
			} catch (_: SecurityException) {
				false
			}

	fun isPermissionGranted(
		context: Context,
		permission: String,
	): Boolean =
		when (permission) {
			Manifest.permission_group.STORAGE -> isStoragePermissionGranted(context)
			Manifest.permission.REQUEST_INSTALL_PACKAGES -> canRequestPackageInstalls(context)
			Manifest.permission.SYSTEM_ALERT_WINDOW -> canDrawOverlays(context)
			else -> checkSelfPermission(context, permission)
		}

	fun checkSelfPermission(
		context: Context,
		permission: String,
	): Boolean =
		ActivityCompat.checkSelfPermission(
			context,
			permission,
		) == PackageManager.PERMISSION_GRANTED
}
