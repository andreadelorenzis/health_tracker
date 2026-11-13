package it.andrea.gymtracker

import org.junit.Assert.assertEquals
import org.junit.Test

class VoiceTest {
    @Test
    fun numeri_in_lettere() {
        assertEquals(10.0, Voice.number("dieci"))
        assertEquals(22.0, Voice.number("ventidue"))
        assertEquals(21.0, Voice.number("ventuno"))
        assertEquals(38.0, Voice.number("trentotto"))
        assertEquals(80.0, Voice.number("ottanta"))
        assertEquals(120.0, Voice.number("centoventi"))
        assertEquals(82.5, Voice.number("82,5"))
        assertEquals(null, Voice.number("panca"))
    }

    @Test
    fun comandi_base() {
        assertEquals(VoiceCommand.Complete, Voice.parse("fatto"))
        assertEquals(VoiceCommand.Complete, Voice.parse("Completata"))
        assertEquals(VoiceCommand.Skip, Voice.parse("salta"))
        assertEquals(VoiceCommand.SkipRest, Voice.parse("salta il recupero"))
        assertEquals(VoiceCommand.AddSet, Voice.parse("aggiungi una serie"))
        assertEquals(VoiceCommand.RemoveSet, Voice.parse("togli una serie"))
    }

    @Test
    fun valori() {
        assertEquals(VoiceCommand.Values(10, null, false), Voice.parse("dieci ripetizioni"))
        assertEquals(VoiceCommand.Values(null, 80.0, false), Voice.parse("ottanta chili"))
        assertEquals(VoiceCommand.Values(8, 62.5, true), Voice.parse("fatte 8 ripetizioni con 62 e mezzo chili"))
        assertEquals(VoiceCommand.Values(8, 60.0, false), Voice.parse("8 per 60"))
        assertEquals(VoiceCommand.Values(null, 82.5, false), Voice.parse("82,5 kg"))
    }

    @Test
    fun il_resto_va_all_assistente() {
        val c = Voice.parse("sostituisci la panca con le croci ai cavi")
        assertEquals(VoiceCommand.Assistant("sostituisci la panca con le croci ai cavi"), c)
    }
}
