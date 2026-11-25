package io.github.andreadelorenzis.healthsync

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject

class Prefs(context: Context) {
    private val sp = context.getSharedPreferences("healthsync", Context.MODE_PRIVATE)

    var serverUrl: String
        get() = sp.getString("server_url", "") ?: ""
        set(v) = sp.edit().putString("server_url", v.trim().trimEnd('/')).apply()

    var token: String
        get() = sp.getString("token", "") ?: ""
        set(v) = sp.edit().putString("token", v.trim()).apply()

    /** FC massima del server (ultima letta), per le zone dell'app Palestra sull'orologio. */
    var hrMax: Int
        get() = sp.getInt("hr_max", 190)
        set(v) = sp.edit().putInt("hr_max", v).apply()

    /** Fin dove è arrivata una sincronizzazione interrotta (epoch ms); 0 = nessuna da riprendere. */
    var resumeFrom: Long
        get() = sp.getLong("resume_from", 0)
        set(v) = sp.edit().putLong("resume_from", v).apply()

    val status: String get() = sp.getString("status", "Mai sincronizzato") ?: ""
    val statusAt: Long get() = sp.getLong("status_at", 0)

    fun setStatus(msg: String) {
        sp.edit().putString("status", msg).putLong("status_at", System.currentTimeMillis()).apply()
    }

    /** Ultime sincronizzazioni, la più recente per prima: per vedere se quelle automatiche partono davvero. */
    data class SyncLog(val at: Long, val trigger: String, val ok: Boolean, val msg: String)

    val history: List<SyncLog>
        get() = runCatching {
            val a = JSONArray(sp.getString("history", "[]"))
            (0 until a.length()).map { a.getJSONObject(it) }
                .map { SyncLog(it.getLong("at"), it.getString("trigger"), it.getBoolean("ok"), it.getString("msg")) }
        }.getOrDefault(emptyList())

    fun addHistory(trigger: String, ok: Boolean, msg: String) {
        val a = JSONArray().put(JSONObject().put("at", System.currentTimeMillis()).put("trigger", trigger).put("ok", ok).put("msg", msg))
        history.take(HISTORY - 1).forEach {
            a.put(JSONObject().put("at", it.at).put("trigger", it.trigger).put("ok", it.ok).put("msg", it.msg))
        }
        sp.edit().putString("history", a.toString()).apply()
    }

    companion object {
        private const val HISTORY = 15
    }
}
