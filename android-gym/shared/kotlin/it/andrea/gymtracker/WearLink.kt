package it.andrea.gymtracker

import android.content.Context
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable

/**
 * Messaggi tra telefono e orologio (Wearable Data Layer). Le due app hanno lo stesso applicationId.
 * - orologio → telefono: /gym/hello (chiede i workout), /gym/session (allenamento finito), /gym/assistant (frase)
 * - telefono → orologio: /gym/templates (workout + nomi), /gym/ack (sessione ricevuta), /gym/reply (risposta assistente)
 */
object WearLink {
    const val HELLO = "/gym/hello"
    const val TEMPLATES = "/gym/templates"
    const val SESSION = "/gym/session"
    const val ACK = "/gym/ack"
    const val ASSISTANT = "/gym/assistant"
    const val REPLY = "/gym/reply"

    /** Manda a tutti i dispositivi collegati. Da chiamare fuori dal thread principale. Ritorna quanti l'hanno ricevuto. */
    fun send(context: Context, path: String, data: String): Int {
        val nodes = Tasks.await(Wearable.getNodeClient(context).connectedNodes)
        var ok = 0
        for (n in nodes) {
            runCatching { Tasks.await(Wearable.getMessageClient(context).sendMessage(n.id, path, data.toByteArray())); ok++ }
        }
        return ok
    }
}
