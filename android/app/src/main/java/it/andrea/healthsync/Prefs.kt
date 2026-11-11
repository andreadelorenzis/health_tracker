package it.andrea.healthsync

import android.content.Context

class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("healthsync", Context.MODE_PRIVATE)

    var serverUrl: String
        get() = sp.getString("server_url", "") ?: ""
        set(v) = sp.edit().putString("server_url", v.trim().trimEnd('/')).apply()

    var token: String
        get() = sp.getString("token", "") ?: ""
        set(v) = sp.edit().putString("token", v.trim()).apply()

    /** Fin dove è arrivata una sincronizzazione interrotta (epoch ms); 0 = nessuna da riprendere. */
    var resumeFrom: Long
        get() = sp.getLong("resume_from", 0)
        set(v) = sp.edit().putLong("resume_from", v).apply()

    val status: String get() = sp.getString("status", "Mai sincronizzato") ?: ""
    val statusAt: Long get() = sp.getLong("status_at", 0)

    fun setStatus(msg: String) {
        sp.edit().putString("status", msg).putLong("status_at", System.currentTimeMillis()).apply()
    }
}
