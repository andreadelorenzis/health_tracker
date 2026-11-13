package it.andrea.gymtracker

/**
 * Comandi vocali base, interpretati sull'orologio anche offline. Tutto il resto va all'assistente.
 * Esempi: "fatto", "salta", "dieci ripetizioni", "ottanta chili", "82,5 kg", "8 per 60", "aggiungi una serie".
 */
sealed interface VoiceCommand {
    data object Complete : VoiceCommand
    data object Skip : VoiceCommand
    data object AddSet : VoiceCommand
    data object RemoveSet : VoiceCommand
    data object SkipRest : VoiceCommand
    data class Values(val reps: Int?, val weight: Double?, val complete: Boolean) : VoiceCommand
    data class Assistant(val text: String) : VoiceCommand
}

object Voice {
    private val UNITS = mapOf(
        "zero" to 0, "un" to 1, "uno" to 1, "una" to 1, "due" to 2, "tre" to 3, "quattro" to 4, "cinque" to 5, "sei" to 6,
        "sette" to 7, "otto" to 8, "nove" to 9, "dieci" to 10, "undici" to 11, "dodici" to 12, "tredici" to 13,
        "quattordici" to 14, "quindici" to 15, "sedici" to 16, "diciassette" to 17, "diciotto" to 18, "diciannove" to 19,
    )
    private val TENS = mapOf("venti" to 20, "trenta" to 30, "quaranta" to 40, "cinquanta" to 50, "sessanta" to 60,
        "settanta" to 70, "ottanta" to 80, "novanta" to 90, "cento" to 100, "duecento" to 200)

    /** Numero italiano scritto in lettere ("ventidue", "centoventi", "sessantacinque e mezzo") o in cifre. */
    fun number(word: String): Double? {
        val w = word.lowercase().trim().replace(',', '.')
        w.toDoubleOrNull()?.let { return it }
        UNITS[w]?.let { return it.toDouble() }
        var rest = w
        var total = 0
        for ((k, v) in TENS.entries.sortedByDescending { it.key.length }) {
            if (rest.startsWith(k)) { total += v; rest = rest.removePrefix(k); break }
            // "ventuno", "trentotto": la vocale finale cade davanti a uno/otto
            val cut = k.dropLast(1)
            if (rest.startsWith(cut) && (rest.removePrefix(cut).startsWith("u") || rest.removePrefix(cut).startsWith("o"))) {
                total += v; rest = rest.removePrefix(cut); break
            }
        }
        if (total == 0) return null
        if (rest.isEmpty()) return total.toDouble()
        val tail = number(rest) ?: return null
        return total + tail
    }

    private fun numbers(text: String): List<Pair<Double, Int>> {
        // "e mezzo" dopo un numero = +0,5
        val words = text.lowercase().replace(Regex("[^a-z0-9àèéìòù.,\\s]"), " ").split(Regex("\\s+")).filter { it.isNotBlank() }
        val out = mutableListOf<Pair<Double, Int>>()
        var i = 0
        while (i < words.size) {
            val n = number(words[i])
            if (n != null) {
                var v = n
                if (i + 2 < words.size && words[i + 1] == "e" && words[i + 2] == "mezzo") { v += 0.5; i += 2 }
                out += v to i
            }
            i++
        }
        return out
    }

    fun parse(text: String): VoiceCommand {
        val t = text.lowercase().trim()
        if (t.isEmpty()) return VoiceCommand.Assistant(text)
        val words = t.split(Regex("\\s+"))
        if (words.size <= 3) {
            if (t.startsWith("fatt") || t.startsWith("complet") || t == "ok" || t == "fatta" || t == "finita") return VoiceCommand.Complete
            if (t.startsWith("salt") && !t.contains("recupero")) return VoiceCommand.Skip
        }
        if (t.contains("recupero") && (t.contains("salt") || t.contains("basta"))) return VoiceCommand.SkipRest
        if ((t.contains("aggiungi") || t.contains("un'altra") || t.contains("altra serie")) && t.contains("serie")) return VoiceCommand.AddSet
        if ((t.contains("togli") || t.contains("rimuovi")) && t.contains("serie")) return VoiceCommand.RemoveSet

        val nums = numbers(t)
        var reps: Int? = null
        var weight: Double? = null
        val repWord = Regex("ripetizion|rip\\b|volte")
        val kgWord = Regex("chil|kg|kilo")
        for ((v, idx) in nums) {
            val after = words.drop(idx + 1).take(2).joinToString(" ")
            when {
                kgWord.containsMatchIn(after) -> weight = v
                repWord.containsMatchIn(after) -> reps = v.toInt()
            }
        }
        // "8 per 60" = 8 ripetizioni con 60 kg
        if (reps == null && weight == null && nums.size == 2 && t.contains(" per ")) {
            reps = nums[0].first.toInt(); weight = nums[1].first
        }
        if (reps != null || weight != null) {
            val complete = t.startsWith("fatt") || t.contains("fatte") || t.contains("fatto")
            return VoiceCommand.Values(reps, weight, complete)
        }
        return VoiceCommand.Assistant(text)
    }
}
