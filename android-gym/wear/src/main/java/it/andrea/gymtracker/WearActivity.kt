package it.andrea.gymtracker

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.RecognizerIntent
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.wear.compose.material.Button
import androidx.wear.compose.material.ButtonDefaults
import androidx.wear.compose.material.Chip
import androidx.wear.compose.material.ChipDefaults
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Text
import com.google.android.gms.wearable.MessageClient
import com.google.android.gms.wearable.Wearable
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.time.Duration
import java.time.Instant

private val ACCENT = Color(0xFFFF7A33)

/**
 * App dell'orologio: modalità workout al polso, offline.
 * I workout arrivano dal telefono; l'allenamento finito torna al telefono, che lo invia al server.
 */
class WearActivity : ComponentActivity() {
    private val hr = mutableStateOf<Int?>(null)
    private val hrLog = mutableListOf<Pair<Long, Int>>()        // (istante ms, bpm) dall'inizio dell'allenamento
    private var sensorListener: SensorEventListener? = null
    var onMessage: ((String, String) -> Unit)? = null
    private val messageListener = MessageClient.OnMessageReceivedListener { ev -> onMessage?.invoke(ev.path, String(ev.data)) }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.BODY_SENSORS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(arrayOf(Manifest.permission.BODY_SENSORS), 1)
        }
        setContent { MaterialTheme { WearApp(this) } }
    }

    override fun onResume() {
        super.onResume()
        Wearable.getMessageClient(this).addListener(messageListener)
        startHeartRate()
    }

    override fun onPause() {
        super.onPause()
        Wearable.getMessageClient(this).removeListener(messageListener)
        sensorListener?.let { getSystemService(SensorManager::class.java)?.unregisterListener(it) }
        sensorListener = null
    }

    private fun startHeartRate() {
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.BODY_SENSORS) != PackageManager.PERMISSION_GRANTED) return
        val sm = getSystemService(SensorManager::class.java) ?: return
        val sensor = sm.getDefaultSensor(Sensor.TYPE_HEART_RATE) ?: return
        sensorListener = object : SensorEventListener {
            override fun onSensorChanged(e: SensorEvent) {
                val bpm = e.values.firstOrNull()?.toInt() ?: return
                if (bpm in 30..230) {
                    hr.value = bpm
                    synchronized(hrLog) { hrLog += System.currentTimeMillis() to bpm; if (hrLog.size > 20_000) hrLog.removeAt(0) }
                }
            }
            override fun onAccuracyChanged(s: Sensor?, a: Int) {}
        }
        sm.registerListener(sensorListener, sensor, SensorManager.SENSOR_DELAY_NORMAL)
    }

    fun heartRate(): Int? = hr.value

    /** FC media e massima tra due istanti (per la serie appena completata). */
    fun hrBetween(fromMs: Long, toMs: Long): Pair<Double, Int>? = synchronized(hrLog) {
        val v = hrLog.filter { it.first in fromMs..toMs }.map { it.second }
        if (v.isEmpty()) null else v.average() to v.max()
    }
}

@Composable
private fun WearApp(activity: WearActivity) {
    val ctx = LocalContext.current
    val store = remember { Store(ctx) }
    var version by remember { mutableIntStateOf(0) }
    var info by remember { mutableStateOf("") }

    // messaggi dal telefono: workout, conferme di ricezione, risposte dell'assistente
    LaunchedEffect(Unit) {
        activity.onMessage = { path, data ->
            when (path) {
                WearLink.TEMPLATES -> runCatching {
                    val o = JSONObject(data)
                    store.saveTemplates(o.getJSONArray("templates"))
                    store.saveExercises(o.optJSONArray("exercises") ?: JSONArray())
                    info = "Workout aggiornati"
                    version++
                }
                WearLink.ACK -> { store.markSynced(data); version++ }
                WearLink.REPLY -> info = data
            }
        }
        withContext(Dispatchers.IO) {
            runCatching {
                WearLink.send(ctx, WearLink.HELLO, "")
                // allenamenti finiti ma non ancora consegnati al telefono
                store.sessions().filter { it.optString("status") != "in_progress" && !it.optBoolean("synced") }
                    .forEach { WearLink.send(ctx, WearLink.SESSION, it.toString()) }
            }
        }
    }

    val active = remember(version) { store.active() }
    if (active != null) WorkoutWear(activity, store, active, info, onInfo = { info = it }) { version++ }
    else Home(store, version, info) { t -> store.save(Plan.start(t).put("source", "wear")); version++ }
}

@Composable
private fun Home(store: Store, version: Int, info: String, start: (JSONObject?) -> Unit) {
    val templates = remember(version) { store.templates() }
    val pending = remember(version) { store.sessions().count { it.optString("status") != "in_progress" && !it.optBoolean("synced") } }
    Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 14.dp, vertical = 28.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("Palestra", fontWeight = FontWeight.Bold, fontSize = 18.sp)
        if (templates.isEmpty()) Text("Apri l'app sul telefono e sincronizza per avere i workout", fontSize = 12.sp, textAlign = TextAlign.Center)
        templates.forEach { t ->
            Chip(onClick = { start(t) }, label = { Text(t.optString("name")) },
                secondaryLabel = { Text("${t.optInt("exercise_count")} esercizi") }, modifier = Modifier.fillMaxWidth())
        }
        Chip(onClick = { start(null) }, label = { Text("Libero") }, colors = ChipDefaults.secondaryChipColors(), modifier = Modifier.fillMaxWidth())
        if (pending > 0) Text("$pending allenamenti da consegnare al telefono", fontSize = 11.sp, textAlign = TextAlign.Center)
        if (info.isNotBlank()) Text(info, fontSize = 11.sp, textAlign = TextAlign.Center)
    }
}

@Composable
private fun WorkoutWear(activity: WearActivity, store: Store, s: JSONObject, info: String, onInfo: (String) -> Unit, changed: () -> Unit) {
    val ctx = LocalContext.current
    var version by remember { mutableIntStateOf(0) }
    var cur by remember { mutableStateOf(Plan.next(s)) }
    var restUntil by remember { mutableLongStateOf(0L) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var setStart by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var confirmEnd by remember { mutableStateOf(false) }
    val scope = androidx.compose.runtime.rememberCoroutineScope()

    fun save() { store.save(s); version++ }
    LaunchedEffect(Unit) {
        while (true) {
            delay(500)
            now = System.currentTimeMillis()
            if (restUntil in 1..now) {
                restUntil = 0
                ctx.getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 400, 150, 400), -1))
            }
        }
    }

    val p = cur?.takeIf { it.first < s.getJSONArray("exercises").length() && it.second < s.getJSONArray("exercises").getJSONObject(it.first).getJSONArray("sets").length() }
    val ex = p?.let { s.getJSONArray("exercises").getJSONObject(it.first) }
    val st = p?.let { Plan.set(s, it) }
    var reps by remember(st, version) { mutableStateOf(st?.optIntOrNull("reps") ?: st?.optIntOrNull("target_reps") ?: 0) }
    var kg by remember(st, version) { mutableStateOf(st?.optDoubleOrNull("weight_kg") ?: st?.optDoubleOrNull("target_weight_kg") ?: 0.0) }

    fun complete() {
        val set = st ?: return
        Plan.complete(set, reps, kg.takeIf { it > 0 }, null)
        set.put("started_at", Instant.ofEpochMilli(setStart).toString())
        activity.hrBetween(setStart, System.currentTimeMillis())?.let { (avg, max) -> set.put("hr_avg", Math.round(avg * 10) / 10.0).put("hr_max", max) }
        val rest = set.optIntOrNull("rest_s") ?: ex?.optIntOrNull("rest_s")
        cur = Plan.next(s)
        if (rest != null && rest > 0 && cur != null) restUntil = System.currentTimeMillis() + rest * 1000L
        setStart = System.currentTimeMillis()
        save()
    }

    // voce: comandi base qui, il resto all'assistente tramite il telefono
    val voice = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        val text = r.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull() ?: return@rememberLauncherForActivityResult
        when (val c = Voice.parse(text)) {
            VoiceCommand.Complete -> complete()
            VoiceCommand.Skip -> { st?.put("status", "skipped"); cur = Plan.next(s); save() }
            VoiceCommand.AddSet -> { p?.let { Plan.addSet(s, it.first, it.second) }; save() }
            VoiceCommand.RemoveSet -> { p?.let { Plan.removePlannedSet(s, it.first) }; cur = Plan.next(s); save() }
            VoiceCommand.SkipRest -> restUntil = 0
            is VoiceCommand.Values -> { c.reps?.let { reps = it }; c.weight?.let { kg = it }; if (c.complete) complete() }
            is VoiceCommand.Assistant -> {
                onInfo("Chiedo all'assistente…")
                scope.launch(Dispatchers.IO) {
                    val sent = runCatching { WearLink.send(ctx, WearLink.ASSISTANT, text) }.getOrDefault(0)
                    if (sent == 0) onInfo("Telefono non collegato: comando non disponibile offline")
                }
            }
        }
    }

    val elapsed = Duration.between(Instant.parse(s.getString("started_at")), Instant.ofEpochMilli(now)).seconds
    Column(Modifier.verticalScroll(rememberScrollState()).padding(horizontal = 12.dp, vertical = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("${clockW(elapsed)}${activity.heartRate()?.let { " · ♥ $it" } ?: ""}", fontSize = 12.sp)
        if (restUntil > now) {
            Text("Recupero", fontSize = 12.sp)
            Text(clockW((restUntil - now) / 1000 + 1), fontSize = 34.sp, fontWeight = FontWeight.Bold)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Button(onClick = { restUntil += 15_000 }, modifier = Modifier.size(40.dp), colors = ButtonDefaults.secondaryButtonColors()) { Text("+15") }
                Button(onClick = { restUntil = 0 }, modifier = Modifier.size(40.dp)) { Text("»") }
            }
        }
        if (ex == null || st == null) {
            Text("Serie finite 💪", fontWeight = FontWeight.Bold)
        } else {
            Text(ex.optString("name"), fontWeight = FontWeight.Bold, textAlign = TextAlign.Center, fontSize = 15.sp)
            val sets = ex.getJSONArray("sets")
            Text("Serie ${(0 until sets.length()).indexOfFirst { sets.getJSONObject(it) === st } + 1}/${sets.length()} · ${Plan.target(st)}",
                fontSize = 11.sp, textAlign = TextAlign.Center)
            StepRow("rip.", reps.toString(), { reps = (reps - 1).coerceAtLeast(0) }) { reps += 1 }
            StepRow("kg", Plan.fmt(kg), { kg = (kg - 2.5).coerceAtLeast(0.0) }) { kg += 2.5 }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Button(onClick = { st.put("status", "skipped"); cur = Plan.next(s); setStart = System.currentTimeMillis(); save() },
                    colors = ButtonDefaults.secondaryButtonColors()) { Text("Salta", fontSize = 11.sp) }
                Button(onClick = { complete() }, modifier = Modifier.size(64.dp), colors = ButtonDefaults.buttonColors(backgroundColor = ACCENT)) { Text("✓", fontSize = 22.sp) }
                Button(onClick = { Plan.addSet(s, p.first, p.second); save() }, colors = ButtonDefaults.secondaryButtonColors()) { Text("+1", fontSize = 11.sp) }
            }
        }
        Chip(onClick = {
            voice.launch(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "it-IT")
                .putExtra(RecognizerIntent.EXTRA_PROMPT, "es. dieci ripetizioni, fatto"))
        }, label = { Text("🎤 Voce") }, colors = ChipDefaults.secondaryChipColors(), modifier = Modifier.fillMaxWidth())
        if (info.isNotBlank()) Text(info, fontSize = 11.sp, textAlign = TextAlign.Center)
        // visuale dell'intero allenamento: tocco su un esercizio per andare alla sua prossima serie
        val exs = s.getJSONArray("exercises")
        for (i in 0 until exs.length()) {
            val e = exs.getJSONObject(i)
            val sets = e.getJSONArray("sets")
            val done = (0 until sets.length()).count { sets.getJSONObject(it).optString("status") != "planned" }
            Chip(onClick = {
                val j = (0 until sets.length()).firstOrNull { sets.getJSONObject(it).optString("status") == "planned" }
                if (j != null) { cur = i to j; restUntil = 0; version++ }
            }, label = { Text(e.optString("name"), fontSize = 12.sp) }, secondaryLabel = { Text("$done/${sets.length()} serie") },
                colors = if (p?.first == i) ChipDefaults.primaryChipColors() else ChipDefaults.secondaryChipColors(), modifier = Modifier.fillMaxWidth())
        }
        if (!confirmEnd) Chip(onClick = { confirmEnd = true }, label = { Text("Termina") }, modifier = Modifier.fillMaxWidth())
        else Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Button(onClick = { confirmEnd = false }, colors = ButtonDefaults.secondaryButtonColors()) { Text("No", fontSize = 11.sp) }
            Button(onClick = {
                Plan.finish(s, null, "")
                store.save(s)
                scope.launch(Dispatchers.IO) {
                    val sent = runCatching { WearLink.send(ctx, WearLink.SESSION, s.toString()) }.getOrDefault(0)
                    onInfo(if (sent > 0) "Allenamento inviato al telefono" else "Salvato sull'orologio: lo invio quando il telefono è collegato")
                }
                changed()
            }, colors = ButtonDefaults.buttonColors(backgroundColor = ACCENT)) { Text("Fine", fontSize = 11.sp) }
        }
    }
}

@Composable
private fun StepRow(label: String, value: String, minus: () -> Unit, plus: () -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Button(onClick = minus, modifier = Modifier.size(36.dp), colors = ButtonDefaults.secondaryButtonColors()) { Text("−") }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text(value, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            Text(label, fontSize = 10.sp)
        }
        Button(onClick = plus, modifier = Modifier.size(36.dp), colors = ButtonDefaults.secondaryButtonColors()) { Text("+") }
    }
}

private fun clockW(seconds: Long): String {
    val s = seconds.coerceAtLeast(0)
    return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s % 3600 / 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
}

fun JSONObject.optIntOrNull(k: String): Int? = if (has(k) && !isNull(k)) optInt(k) else null
fun JSONObject.optDoubleOrNull(k: String): Double? = if (has(k) && !isNull(k)) optDouble(k).takeUnless { it.isNaN() } else null
