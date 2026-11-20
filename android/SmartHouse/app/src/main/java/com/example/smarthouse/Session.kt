package com.example.smarthouse

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.KeyGenerator
import javax.crypto.Mac
import javax.crypto.SecretKey
import javax.crypto.SecretKeyFactory
import javax.crypto.spec.PBEKeySpec
import org.json.JSONObject

/** Single-phone, offline issuer. A session can only be verified by this installation. */
class Session(context: Context) {
    private val prefs = context.getSharedPreferences("local_account", Context.MODE_PRIVATE)
    private val random = SecureRandom()
    private val alias = "sreda.jwt.signing.v1"
    val owner: String?
        get() = prefs.getString("owner", null)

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

    fun enter(name: String, pass: String, register: Boolean) {
        if (register) {
            require(owner == null) { "Локальный профиль уже создан." }
            require(name.trim().length in 2..40) { "Введите имя длиной от 2 до 40 символов." }
            require(pass.length in 8..256) { "Пароль должен содержать от 8 до 256 символов." }
        } else {
            val salt = prefs.getString("salt", null)
            val stored = prefs.getString("hash", null)
            require(
                salt != null &&
                    stored != null &&
                    MessageDigest.isEqual(hash(pass, decode(salt)), decode(stored)) &&
                    name.trim() == owner
            ) {
                "Проверьте имя и пароль."
            }
        }
        val now = System.currentTimeMillis() / 1000
        val id = encode(nonce())
        val header = encode("""{"alg":"HS256","typ":"JWT"}""".toByteArray())
        val body =
            JSONObject()
                .put("iss", "sreda.local")
                .put("aud", "sreda.android")
                .put("sub", name.trim())
                .put("jti", id)
                .put("iat", now)
                .put("exp", now + 86400)
        val data = header + "." + encode(body.toString().toByteArray())
        val token = data + "." + encode(sign(data))
        val editor = prefs.edit().putString("jwt", token).putString("id", id)
        if (register) {
            val salt = nonce()
            editor
                .putString("owner", name.trim())
                .putString("salt", encode(salt))
                .putString("hash", encode(hash(pass, salt)))
        }
        check(editor.commit()) { "Не удалось сохранить профиль." }
    }

    fun active(now: Long = System.currentTimeMillis() / 1000): Boolean {
        val token = prefs.getString("jwt", null) ?: return false
        return runCatching {
                val parts = token.split('.')
                require(parts.size == 3)
                val header = JSONObject(String(decode(parts[0]), Charsets.UTF_8))
                require(header.getString("alg") == "HS256" && header.getString("typ") == "JWT")
                require(MessageDigest.isEqual(sign(parts[0] + "." + parts[1]), decode(parts[2])))
                val claims = JSONObject(String(decode(parts[1]), Charsets.UTF_8))
                claims.getString("iss") == "sreda.local" &&
                    claims.getString("aud") == "sreda.android" &&
                    claims.getString("sub") == owner &&
                    claims.getString("jti") == prefs.getString("id", null) &&
                    claims.getLong("iat") <= now &&
                    now < claims.getLong("exp")
            }
            .getOrDefault(false)
    }

    fun logout() {
        prefs.edit().remove("jwt").remove("id").commit()
    }
}
