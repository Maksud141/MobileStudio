package org.appdevforall.codeonthego.analytics

import android.os.Bundle
import com.google.firebase.analytics.FirebaseAnalytics
import com.google.firebase.analytics.ktx.analytics
import com.google.firebase.ktx.Firebase
import org.appdevforall.codeonthego.analytics.gradle.BuildCompletedMetric
import org.appdevforall.codeonthego.analytics.gradle.BuildStartedMetric
import org.appdevforall.codeonthego.analytics.gradle.StrategySelectedMetric
import org.slf4j.LoggerFactory
import java.util.concurrent.TimeUnit

interface IAnalyticsManager {
	fun initialize()

	fun trackAppOpen()

	fun startSession()

	fun endSession()

	fun trackProjectOpened(projectPath: String)

	fun trackFeatureUsed(featureName: String)

	fun trackError(
		errorType: String,
		errorMessage: String,
	)

	fun setUserProperty(
		key: String,
		value: String,
	)

	fun trackScreenView(screenName: String)

	fun trackBuildRun(metric: BuildStartedMetric) = trackMetric(metric)

	fun trackGradleStrategySelected(metric: StrategySelectedMetric) = trackMetric(metric)

	fun trackBuildCompleted(metric: BuildCompletedMetric) = trackMetric(metric)

	fun trackDeepLink(metric: DeepLinkMetric) = trackMetric(metric)

	fun trackMetric(metric: Metric)
}

class AnalyticsManager : IAnalyticsManager {
	@Volatile
	private var consentGranted = false

	// MobileStudio Play build ships without google-services.json (no data
	// collection), so the default FirebaseApp is never initialized and
	// Firebase.analytics throws IllegalStateException. Analytics must be a
	// no-op then, never a crash.
	private val analytics: FirebaseAnalytics? by lazy {
		runCatching {
			Firebase.analytics.apply {
				setAnalyticsCollectionEnabled(consentGranted)
			}
		}.onFailure { log.warn("Analytics unavailable, continuing without it", it) }
			.getOrNull()
	}

	private inline fun safe(block: FirebaseAnalytics.() -> Unit) {
		runCatching { analytics?.block() }
			.onFailure { log.warn("Dropping analytics event", it) }
	}

	private var sessionStartTime: Long = 0

	override fun initialize() {
		consentGranted = true
		safe { setAnalyticsCollectionEnabled(true) }
		trackAppOpen()
		startSession()
	}

	override fun trackAppOpen() {
		val bundle =
			Bundle().apply {
				putLong("timestamp", System.currentTimeMillis())
			}
		safe { logEvent("app_opened", bundle) }

		val dauBundle =
			Bundle().apply {
				putLong("date", System.currentTimeMillis())
			}
		safe { logEvent("daily_active_user", dauBundle) }
	}

	override fun startSession() {
		sessionStartTime = System.currentTimeMillis()
		val bundle =
			Bundle().apply {
				putLong("timestamp", sessionStartTime)
			}
		safe { logEvent("session_started", bundle) }
	}

	override fun endSession() {
		if (sessionStartTime > 0) {
			val sessionDuration = System.currentTimeMillis() - sessionStartTime
			val durationInMinutes = TimeUnit.MILLISECONDS.toMinutes(sessionDuration)

			val endBundle =
				Bundle().apply {
					putLong("duration_ms", sessionDuration)
					putLong("duration_minutes", durationInMinutes)
				}
			safe { logEvent("session_ended", endBundle) }

			val stickinessBundle =
				Bundle().apply {
					putLong("session_minutes", durationInMinutes)
					putLong("timestamp", System.currentTimeMillis())
				}
			safe { logEvent("time_spent_in_app", stickinessBundle) }

			sessionStartTime = 0
		}
	}

	override fun trackProjectOpened(projectPath: String) {
		val bundle =
			Bundle().apply {
				putLong("project_hash", projectPath.hashCode().toLong())
				putLong("timestamp", System.currentTimeMillis())
			}
		safe { logEvent("project_opened", bundle) }
	}

	override fun trackFeatureUsed(featureName: String) {
		val bundle =
			Bundle().apply {
				putString("feature_name", featureName)
				putLong("timestamp", System.currentTimeMillis())
			}
		safe { logEvent("feature_used", bundle) }
	}

	override fun trackError(
		errorType: String,
		errorMessage: String,
	) {
		val bundle =
			Bundle().apply {
				putString("error_type", errorType)
				putLong("error_hash", errorMessage.hashCode().toLong())
				putLong("timestamp", System.currentTimeMillis())
			}
		safe { logEvent("app_error", bundle) }
	}

	override fun setUserProperty(
		key: String,
		value: String,
	) {
		safe { setUserProperty(key, value) }
	}

	override fun trackScreenView(screenName: String) {
		val bundle =
			Bundle().apply {
				putString(FirebaseAnalytics.Param.SCREEN_NAME, screenName)
				putString(FirebaseAnalytics.Param.SCREEN_CLASS, screenName)
			}
		safe { logEvent(FirebaseAnalytics.Event.SCREEN_VIEW, bundle) }
	}

	override fun trackMetric(metric: Metric) {
		val bundle = metric.asBundle()
		bundle.putLong("timestamp", System.currentTimeMillis())

		// Reaching `analytics` initializes FirebaseAnalytics, which throws outright when the default
		// FirebaseApp was never initialized in this process. Measuring a feature must never be able
		// to break it: DeepLinkActivity is exported and logs before it does anything else, so an
		// uninitialized Firebase would turn every incoming link into a crash rather than a lost
		// event. Swallowed at this one choke point so no metric call site has to guard for itself.
		try {
			safe { logEvent(metric.eventName, bundle) }
		} catch (e: IllegalStateException) {
			log.warn("Dropping metric {}: analytics unavailable.", metric.eventName, e)
		}
	}

	private companion object {
		private val log = LoggerFactory.getLogger(AnalyticsManager::class.java)
	}
}
