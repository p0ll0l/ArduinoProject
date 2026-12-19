package com.example.smarthouse

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import java.text.Normalizer
import java.util.Locale
import javax.crypto.KeyGenerator
import javax.crypto.Mac
import javax.crypto.SecretKey
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec
import org.json.JSONObject

internal data class LocalProfile(val id: String, val name: String) {
    val databaseName: String
        get() = if (id == LEGACY_ID) "climate.db" else "climate-$id.db"

    val preferencesName: String
        get() = if (id == LEGACY_ID) "station" else "station-$id"

    companion object {
        const val LEGACY_ID = "legacy"
    }
}

/** Single-phone, offline issuer. A session can only be verified by this installation. */
class Session(context: Context) {
    private val prefs = context.getSharedPreferences("local_account", Context.MODE_PRIVATE)
    private val random = SecureRandom()
    private val alias = "sreda.jwt.signing.v1"

    private data class Credentials(val profile: LocalProfile, val salt: String, val digest: String)

    val owner: String?
        get() = selectedProfile()?.name

    private fun profileKey(name: String): String =
        Normalizer.normalize(name.trim(), Normalizer.Form.NFC).lowercase(Locale.ROOT)

    private fun profiles() = JSONObject(prefs.getString("profiles", "{}") ?: "{}")

    private fun legacyCredentials(): Credentials? {
        val name = prefs.getString("owner", null) ?: return null
        val salt = prefs.getString("salt", null) ?: return null
        val digest = prefs.getString("hash", null) ?: return null
        return Credentials(LocalProfile(LocalProfile.LEGACY_ID, name), salt, digest)
    }

    private fun credentials(key: String, profiles: JSONObject): Credentials? {
        val saved = profiles.optJSONObject(key)
        if (saved != null) {
            val profile = LocalProfile(saved.getString("id"), saved.getString("name"))
            return Credentials(profile, saved.getString("salt"), saved.getString("hash"))
        }
        return legacyCredentials()?.takeIf { profileKey(it.profile.name) == key }
    }

    private fun selectedProfile(): LocalProfile? {
        val selected =
            prefs.getString("selectedProfile", null) ?: return legacyCredentials()?.profile
        return credentials(selected, profiles())?.profile
    }

    private val key: SecretKey by lazy {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)
            ?: KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_HMAC_SHA256, "AndroidKeyStore")
                .run {
                    init(
                        KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
                            .setDigests(KeyProperties.DIGEST_SHA256)
                            .build()
                    )
                    generateKey()
                }
    }

    private fun encode(b: ByteArray) =
        Base64.encodeToString(b, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)

    private fun decode(s: String) = Base64.decode(s, Base64.URL_SAFE or Base64.NO_WRAP)

    private fun hash(pass: String, salt: ByteArray): ByteArray {
        val spec = PBEKeySpec(pass.toCharArray(), salt, 210_000, 256)
        return try {
            SecretKeyFactory.getInstance("PBKDF2WithHmacSHA256").generateSecret(spec).encoded
        } finally {
            spec.clearPassword()
        }
    }

    private fun sign(s: String): ByteArray =
        Mac.getInstance("HmacSHA256").run {
            init(key)
            doFinal(s.toByteArray(Charsets.US_ASCII))
        }

    private fun nonce() = ByteArray(18).also(random::nextBytes)

    internal fun enter(name: String, pass: String, register: Boolean): LocalProfile =
        synchronized(writeLock) {
            val displayName = name.trim()
            val normalized = profileKey(displayName)
            val profiles = profiles()
            val saved = credentials(normalized, profiles)
            val profile =
                if (register) {
                    require(displayName.length in 2..40) {
                        "Введите имя длиной от 2 до 40 символов."
                    }
                    require(pass.length in 8..256) {
                        "Пароль должен содержать от 8 до 256 символов."
                    }
                    require(saved == null) { "Профиль с таким именем уже есть." }
                    val newProfile = LocalProfile(encode(nonce()), displayName)
                    val salt = nonce()
                    profiles.put(
                        normalized,
                        JSONObject()
                            .put("id", newProfile.id)
                            .put("name", newProfile.name)
                            .put("salt", encode(salt))
                            .put("hash", encode(hash(pass, salt))),
                    )
                    newProfile
                } else {
                    require(
                        saved != null &&
                            pass.length in 8..256 &&
                            MessageDigest.isEqual(
                                hash(pass, decode(saved.salt)),
                                decode(saved.digest),
                            )
                    ) {
                        "Проверьте имя и пароль."
                    }
                    saved.profile
                }
            val now = System.currentTimeMillis() / 1000
            val id = encode(nonce())
            val header = encode("""{"alg":"HS256","typ":"JWT"}""".toByteArray())
            val body =
                JSONObject()
                    .put("iss", "sreda.local")
                    .put("aud", "sreda.android")
                    .put("sub", profile.name)
                    .put("pid", profile.id)
                    .put("jti", id)
                    .put("iat", now)
                    .put("exp", now + 86400)
            val data = header + "." + encode(body.toString().toByteArray())
            val token = data + "." + encode(sign(data))
            val editor =
                prefs
                    .edit()
                    .putString("jwt", token)
                    .putString("id", id)
                    .putString("selectedProfile", normalized)
            if (register) editor.putString("profiles", profiles.toString())
            check(editor.commit()) { "Не удалось сохранить профиль." }
            profile
        }

    fun active(now: Long = System.currentTimeMillis() / 1000): Boolean = activeProfile(now) != null

    internal fun activeProfile(now: Long = System.currentTimeMillis() / 1000): LocalProfile? {
        val token = prefs.getString("jwt", null) ?: return null
        return runCatching {
                val profile = selectedProfile() ?: return null
                val parts = token.split('.')
                require(parts.size == 3)
                val header = JSONObject(String(decode(parts[0]), Charsets.UTF_8))
                require(header.getString("alg") == "HS256" && header.getString("typ") == "JWT")
                require(MessageDigest.isEqual(sign(parts[0] + "." + parts[1]), decode(parts[2])))
                val claims = JSONObject(String(decode(parts[1]), Charsets.UTF_8))
                val profileId =
                    if (claims.has("pid")) claims.getString("pid") else LocalProfile.LEGACY_ID
                val valid =
                    claims.getString("iss") == "sreda.local" &&
                        claims.getString("aud") == "sreda.android" &&
                        claims.getString("sub") == profile.name &&
                        profileId == profile.id &&
                        claims.getString("jti") == prefs.getString("id", null) &&
                        claims.getLong("iat") <= now &&
                        now < claims.getLong("exp")
                profile.takeIf { valid }
            }
            .getOrNull()
    }

    fun logout() {
        synchronized(writeLock) { prefs.edit().remove("jwt").remove("id").commit() }
    }

    private companion object {
        val writeLock = Any()
    }
}
