package it.andrea.gymtracker

import android.graphics.BitmapFactory
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.isSystemInDarkTheme
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.time.Duration
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private val ACCENT = Color(0xFFE8590C)
private val DAY = DateTimeFormatter.ofPattern("EEE d MMM, HH:mm").withZone(ZoneId.systemDefault())
private val TYPES = mapOf("warmup" to "Riscaldamento", "normal" to "Normale", "drop" to "Drop set", "failure" to "A cedimento", "amrap" to "Max ripetizioni")

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        SyncWorker.schedule(this)
        setContent {
            val scheme = if (isSystemInDarkTheme()) darkColorScheme(primary = ACCENT) else lightColorScheme(primary = ACCENT)
            MaterialTheme(colorScheme = scheme) { App() }
        }
    }
}

private sealed interface Screen {
    data object Home : Screen
    data object Settings : Screen
    data object Workout : Screen
    data class Detail(val id: String) : Screen
}

@Composable
private fun App() {
    val ctx = LocalContext.current
    val store = remember { Store(ctx) }
    var screen by remember { mutableStateOf<Screen>(if (store.active() != null) Screen.Workout else Screen.Home) }
    BackHandler(enabled = screen != Screen.Home) { screen = Screen.Home }
    Scaffold { pad ->
        Column(Modifier.padding(pad).fillMaxSize()) {
            when (val s = screen) {
                Screen.Home -> Home(store, open = { screen = it })
                Screen.Settings -> Settings(onDone = { screen = Screen.Home })
                Screen.Workout -> WorkoutScreen(store, onExit = { screen = it })
                is Screen.Detail -> Detail(store, s.id, onBack = { screen = Screen.Home })
            }
        }
    }
}

// ---------- home ----------

@Composable
private fun Home(store: Store, open: (Screen) -> Unit) {
    val ctx = LocalContext.current
    val prefs = remember { Prefs(ctx) }
    val scope = rememberCoroutineScope()
    var refresh by remember { mutableIntStateOf(0) }
    var status by remember { mutableStateOf(prefs.status) }
    var busy by remember { mutableStateOf(false) }
    val templates = remember(refresh) { store.templates() }
    val sessions = remember(refresh) { store.sessions() }
    val active = sessions.firstOrNull { it.optString("status") == "in_progress" }

    fun start(t: JSONObject?) {
        store.save(Plan.start(t))
        open(Screen.Workout)
    }

    LazyColumn(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Palestra", fontSize = 26.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                TextButton(onClick = { open(Screen.Settings) }) { Text("Impostazioni") }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(status, style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                OutlinedButton(enabled = !busy, onClick = {
                    busy = true
                    scope.launch {
                        val msg = withContext(Dispatchers.IO) {
                            runCatching { SyncWorker.sync(store, Api(prefs.serverUrl, prefs.token)).also { PhoneWearService.pushTemplates(ctx, store) } }
                                .getOrElse { "Non sincronizzato: ${it.message}" }
                        }
                        prefs.setStatus(msg); status = msg; busy = false; refresh++
                    }
                }) { Text(if (busy) "…" else "Sincronizza") }
            }
        }
        if (active != null) item {
            Card(Modifier.fillMaxWidth().clickable { open(Screen.Workout) }, colors = CardDefaults.cardColors(containerColor = ACCENT.copy(alpha = 0.15f))) {
                Column(Modifier.padding(14.dp)) {
                    Text("⏱ In corso: ${active.optString("name")}", fontWeight = FontWeight.Bold)
                    Text("Tocca per continuare", style = MaterialTheme.typography.bodySmall)
                }
            }
        } else {
            item { Text("Inizia un allenamento", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 8.dp)) }
            items(templates) { t ->
                Card(Modifier.fillMaxWidth().clickable { start(t) }) {
                    Column(Modifier.padding(14.dp)) {
                        Text(t.optString("name"), fontWeight = FontWeight.Bold)
                        Text("${t.optInt("exercise_count")} esercizi · ${t.optInt("set_count")} serie", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
            item {
                OutlinedButton(onClick = { start(null) }, modifier = Modifier.fillMaxWidth()) { Text("Allenamento libero") }
                if (templates.isEmpty()) Text("Nessun workout scaricato: crea i workout dalla dashboard e premi Sincronizza (a casa).",
                    style = MaterialTheme.typography.bodySmall)
            }
        }
        val done = sessions.filter { it.optString("status") != "in_progress" }
        if (done.isNotEmpty()) item { Text("Storico", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 8.dp)) }
        items(done) { s ->
            val sets = Plan.queue(s).map { Plan.set(s, it) }
            Card(Modifier.fillMaxWidth().clickable { open(Screen.Detail(s.getString("id"))) }) {
                Row(Modifier.padding(12.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(s.optString("name"), fontWeight = FontWeight.SemiBold)
                        Text(DAY.format(Instant.parse(s.getString("started_at"))) + " · ${sets.count { it.optString("status") == "done" }} serie" +
                            (if (s.optString("status") == "discarded") " · scartato" else ""), style = MaterialTheme.typography.bodySmall)
                    }
                    Text(if (s.optBoolean("synced")) "✓ inviato" else "da inviare", style = MaterialTheme.typography.bodySmall,
                        color = if (s.optBoolean("synced")) Color.Gray else ACCENT)
                }
            }
        }
    }
}

@Composable
private fun Settings(onDone: () -> Unit) {
    val ctx = LocalContext.current
    val prefs = remember { Prefs(ctx) }
    val scope = rememberCoroutineScope()
    var url by remember { mutableStateOf(prefs.serverUrl) }
    var token by remember { mutableStateOf(prefs.token) }
    var msg by remember { mutableStateOf("") }
    Column(Modifier.padding(16.dp).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Text("Server", fontSize = 22.sp, fontWeight = FontWeight.Bold)
        OutlinedTextField(url, { url = it }, label = { Text("URL, es. http://192.168.1.4:8090") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(token, { token = it }, label = { Text("Token (INGEST_TOKEN del file .env)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = {
                prefs.serverUrl = url; prefs.token = token
                scope.launch {
                    msg = withContext(Dispatchers.IO) {
                        runCatching { Api(prefs.serverUrl, prefs.token).templates(); "Connessione riuscita" }.getOrElse { "Errore: ${it.message}" }
                    }
                }
            }) { Text("Prova connessione") }
            Button(onClick = { prefs.serverUrl = url; prefs.token = token; onDone() }) { Text("Salva") }
        }
        if (msg.isNotEmpty()) Text(msg)
        Text("L'app funziona anche senza rete: gli allenamenti restano sul telefono e vengono inviati quando il server è raggiungibile.",
            style = MaterialTheme.typography.bodySmall)
    }
}

// ---------- modalità workout ----------

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WorkoutScreen(store: Store, onExit: (Screen) -> Unit) {
    val ctx = LocalContext.current
    val session = remember { store.active() }
    if (session == null) { LaunchedEffect(Unit) { onExit(Screen.Home) }; return }
    var version by remember { mutableIntStateOf(0) }
    var cur by remember { mutableStateOf(Plan.next(session)) }
    var restUntil by remember { mutableLongStateOf(0L) }
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var dialog by remember { mutableStateOf<String?>(null) }
    val step = remember { mutableStateOf(2.5) }

    fun save() { store.save(session); version++ }
    LaunchedEffect(Unit) {
        while (true) {
            delay(500)
            now = System.currentTimeMillis()
            if (restUntil in 1..now) {
                restUntil = 0
                (ctx.getSystemService(Vibrator::class.java))?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 300, 150, 300), -1))
            }
        }
    }

    val q = remember(version) { Plan.queue(session) }
    val doneCount = q.count { Plan.set(session, it).optString("status") != "planned" }
    val p = cur?.takeIf { it.first < session.getJSONArray("exercises").length() && it.second < session.getJSONArray("exercises").getJSONObject(it.first).getJSONArray("sets").length() }
    val ex = p?.let { session.getJSONArray("exercises").getJSONObject(it.first) }
    val st = p?.let { Plan.set(session, it) }
    val elapsed = Duration.between(Instant.parse(session.getString("started_at")), Instant.ofEpochMilli(now)).seconds

    LazyColumn(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton(onClick = { onExit(Screen.Home) }) { Text("← Esci") }
                Spacer(Modifier.weight(1f))
                Text("${clock(elapsed)} · $doneCount/${q.size} serie", style = MaterialTheme.typography.bodySmall)
            }
            Text(session.optString("name"), fontSize = 22.sp, fontWeight = FontWeight.Bold)
        }
        if (restUntil > now) item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp).fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                    Text("Recupero")
                    Text(clock((restUntil - now) / 1000 + 1), fontSize = 44.sp, fontWeight = FontWeight.Bold)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { restUntil -= 15_000 }) { Text("−15 s") }
                        OutlinedButton(onClick = { restUntil += 15_000 }) { Text("+15 s") }
                        Button(onClick = { restUntil = 0 }) { Text("Salta") }
                    }
                }
            }
        }
        item {
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (ex == null || st == null) {
                        Text("Serie finite 💪", fontWeight = FontWeight.Bold, fontSize = 18.sp)
                        Text("Aggiungi un esercizio o termina l'allenamento.")
                    } else {
                        var reps by remember(st, version) { mutableStateOf(st.optIntOrNull("reps") ?: st.optIntOrNull("target_reps")) }
                        var kg by remember(st, version) { mutableStateOf(st.optDoubleOrNull("weight_kg") ?: st.optDoubleOrNull("target_weight_kg")) }
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            val img = store.image(ex.getString("exercise_id"))
                            if (img.exists()) BitmapFactory.decodeFile(img.path)?.let {
                                Image(it.asImageBitmap(), null, Modifier.size(96.dp, 76.dp))
                            }
                            Column {
                                if (ex.optString("block_kind") != "straight") AssistChip(onClick = {}, label = { Text("${ex.optString("block_kind")} · giro ${st.optInt("round", 1)}") })
                                Text(ex.optString("name"), fontWeight = FontWeight.Bold, fontSize = 20.sp)
                                val sets = ex.getJSONArray("sets")
                                Text("Serie ${(0 until sets.length()).indexOfFirst { sets.getJSONObject(it) === st } + 1} di ${sets.length()} · ${TYPES[st.optString("set_type")] ?: ""}",
                                    style = MaterialTheme.typography.bodySmall)
                                Text("Obiettivo: ${Plan.target(st)}", style = MaterialTheme.typography.bodySmall)
                            }
                        }
                        Stepper("Ripetizioni", reps?.toDouble(), 1.0) { reps = it?.toInt() }
                        Stepper("Kg (passo ${Plan.fmt(step.value)})", kg, step.value) { kg = it }
                        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            OutlinedButton(onClick = {
                                st.put("status", "skipped"); cur = Plan.next(session); save()
                            }, Modifier.weight(1f)) { Text("Salta") }
                            Button(onClick = {
                                Plan.complete(st, reps, kg?.takeIf { it > 0 }, null)
                                val rest = st.optIntOrNull("rest_s") ?: ex.optIntOrNull("rest_s")
                                cur = Plan.next(session)
                                if (rest != null && rest > 0 && cur != null) restUntil = System.currentTimeMillis() + rest * 1000L
                                save()
                            }, Modifier.weight(2f).height(56.dp)) { Text("✓ Completa", fontSize = 18.sp) }
                        }
                    }
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        if (p != null) {
                            FilledTonalButton(onClick = { Plan.addSet(session, p.first, p.second); save() }) { Text("+ Serie") }
                            FilledTonalButton(onClick = { Plan.addSet(session, p.first, p.second, warmup = true); cur = Plan.next(session); save() }) { Text("+ Riscaldamento") }
                            FilledTonalButton(onClick = { Plan.removePlannedSet(session, p.first); cur = Plan.next(session); save() }) { Text("− Serie") }
                        }
                        FilledTonalButton(onClick = { dialog = "add" }) { Text("+ Esercizio") }
                        FilledTonalButton(onClick = { dialog = "stretch" }) { Text("+ Stretching") }
                        FilledTonalButton(onClick = { step.value = when (step.value) { 2.5 -> 5.0; 5.0 -> 1.25; else -> 2.5 } }) { Text("Passo kg") }
                    }
                }
            }
        }
        item { Text("Tutto l'allenamento", fontWeight = FontWeight.SemiBold) }
        val exs = session.getJSONArray("exercises")
        items((0 until exs.length()).toList(), key = { "$version-$it" }) { i ->
            val e = exs.getJSONObject(i)
            Column {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(e.optString("name"), fontWeight = if (p?.first == i) FontWeight.Bold else FontWeight.Normal, modifier = Modifier.weight(1f))
                    TextButton(onClick = { exs.remove(i); cur = Plan.next(session); save() }) { Text("✕") }
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    val sets = e.getJSONArray("sets")
                    for (j in 0 until sets.length()) {
                        val s = sets.getJSONObject(j)
                        val label = when (s.optString("status")) {
                            "done" -> "✓ ${s.optIntOrNull("reps") ?: ""}${s.optDoubleOrNull("weight_kg")?.let { "×" + Plan.fmt(it) } ?: ""}"
                            "skipped" -> "saltata"
                            else -> Plan.target(s)
                        }
                        AssistChip(onClick = {
                            if (s.optString("status") != "planned") { s.put("status", "planned"); save() }
                            cur = i to j; restUntil = 0
                        }, label = { Text((if (s.optString("set_type") == "warmup") "R " else "") + label) })
                    }
                }
                HorizontalDivider()
            }
        }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedButton(onClick = { dialog = "discard" }, Modifier.weight(1f)) { Text("Scarta") }
                Button(onClick = { dialog = "finish" }, Modifier.weight(1f)) { Text("Termina") }
            }
        }
    }

    when (dialog) {
        "add", "stretch" -> ExercisePicker(store, stretch = dialog == "stretch", onDismiss = { dialog = null }) { id, name ->
            Plan.addExercise(session, id, name, dialog == "stretch"); dialog = null
            if (cur == null) cur = Plan.next(session)
            save()
        }
        "finish" -> {
            var rpe by remember { mutableStateOf("") }
            var notes by remember { mutableStateOf("") }
            AlertDialog(onDismissRequest = { dialog = null }, title = { Text("Termina l'allenamento") }, text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(rpe, { rpe = it.filter(Char::isDigit).take(2) }, label = { Text("Fatica 1-10") },
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), singleLine = true)
                    OutlinedTextField(notes, { notes = it }, label = { Text("Note") })
                }
            }, confirmButton = { Button(onClick = {
                Plan.finish(session, rpe.toIntOrNull(), notes); store.save(session); SyncWorker.soon(ctx); dialog = null
                onExit(Screen.Detail(session.getString("id")))
            }) { Text("Termina") } }, dismissButton = { TextButton(onClick = { dialog = null }) { Text("Continua") } })
        }
        "discard" -> AlertDialog(onDismissRequest = { dialog = null }, title = { Text("Scartare l'allenamento?") },
            text = { Text("Non verrà salvato tra gli allenamenti.") },
            confirmButton = { Button(onClick = {
                session.put("status", "discarded").put("ended_at", Instant.now().toString()); store.save(session); SyncWorker.soon(ctx)
                dialog = null; onExit(Screen.Home)
            }) { Text("Scarta") } }, dismissButton = { TextButton(onClick = { dialog = null }) { Text("Annulla") } })
    }
}

@Composable
private fun Stepper(label: String, value: Double?, step: Double, onChange: (Double?) -> Unit) {
    Column {
        Text(label, style = MaterialTheme.typography.bodySmall)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(onClick = { onChange(((value ?: 0.0) - step).coerceAtLeast(0.0)) }) { Text("−", fontSize = 22.sp) }
            OutlinedTextField(value = value?.let { Plan.fmt(it) } ?: "", onValueChange = { onChange(it.replace(',', '.').toDoubleOrNull()) },
                singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.width(110.dp),
                textStyle = MaterialTheme.typography.headlineSmall)
            OutlinedButton(onClick = { onChange((value ?: 0.0) + step) }) { Text("+", fontSize = 22.sp) }
        }
    }
}

@Composable
private fun ExercisePicker(store: Store, stretch: Boolean, onDismiss: () -> Unit, onPick: (String, String) -> Unit) {
    val all = remember { store.exercises() }
    var q by remember { mutableStateOf("") }
    val shown = remember(q) {
        val words = q.lowercase().split(" ").filter { it.isNotBlank() }
        all.filter { e -> val n = (e.optString("name") + " " + e.optString("name_en")).lowercase(); words.all { it in n } }
            .filter { !stretch || q.isNotBlank() || it.optString("category") == "stretching" }.take(40)
    }
    AlertDialog(onDismissRequest = onDismiss, title = { Text(if (stretch) "Stretching" else "Aggiungi un esercizio") }, text = {
        Column {
            OutlinedTextField(q, { q = it }, label = { Text("Cerca") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            if (all.isEmpty()) Text("Libreria non ancora scaricata: sincronizza una volta a casa.", style = MaterialTheme.typography.bodySmall)
            LazyColumn(Modifier.height(320.dp)) {
                items(shown) { e ->
                    Text(e.optString("name"), Modifier.fillMaxWidth().clickable { onPick(e.getString("id"), e.optString("name")) }.padding(vertical = 10.dp))
                }
            }
        }
    }, confirmButton = {}, dismissButton = { TextButton(onClick = onDismiss) { Text("Chiudi") } })
}

// ---------- dettaglio di un allenamento ----------

@Composable
private fun Detail(store: Store, id: String, onBack: () -> Unit) {
    val s = remember { store.sessions().firstOrNull { it.optString("id") == id } }
    if (s == null) { LaunchedEffect(Unit) { onBack() }; return }
    val exs = s.getJSONArray("exercises")
    var confirmDelete by remember { mutableStateOf(false) }
    LazyColumn(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        item {
            TextButton(onClick = onBack) { Text("← Indietro") }
            Text(s.optString("name"), fontSize = 22.sp, fontWeight = FontWeight.Bold)
            val end = s.optString("ended_at").takeIf { it.isNotBlank() && it != "null" }?.let { Instant.parse(it) }
            Text(DAY.format(Instant.parse(s.getString("started_at"))) +
                (end?.let { " · " + clock(Duration.between(Instant.parse(s.getString("started_at")), it).seconds) } ?: "") +
                (if (s.optBoolean("synced")) " · inviato al server" else " · da inviare"), style = MaterialTheme.typography.bodySmall)
        }
        items((0 until exs.length()).toList()) { i ->
            val e = exs.getJSONObject(i)
            val sets = e.getJSONArray("sets")
            Column {
                Text(e.optString("name"), fontWeight = FontWeight.SemiBold)
                for (j in 0 until sets.length()) {
                    val st = sets.getJSONObject(j)
                    Text("${j + 1}. " + when (st.optString("status")) {
                        "done" -> "${st.optIntOrNull("reps") ?: "?"} rip." + (st.optDoubleOrNull("weight_kg")?.let { " × ${Plan.fmt(it)} kg" } ?: "")
                        "skipped" -> "saltata"
                        else -> "non fatta (${Plan.target(st)})"
                    }, style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
        item {
            Text("Per aggiornare il workout con questa sessione usa la dashboard (Palestra → Storico).", style = MaterialTheme.typography.bodySmall)
            if (!s.optBoolean("synced")) TextButton(onClick = { confirmDelete = true }) { Text("Elimina (non ancora inviato)") }
        }
    }
    if (confirmDelete) AlertDialog(onDismissRequest = { confirmDelete = false }, title = { Text("Eliminare l'allenamento dal telefono?") },
        confirmButton = { Button(onClick = { store.delete(id); onBack() }) { Text("Elimina") } },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Annulla") } })
}

private fun clock(seconds: Long): String {
    val s = seconds.coerceAtLeast(0)
    return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s % 3600 / 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
}

fun JSONObject.optIntOrNull(k: String): Int? = if (has(k) && !isNull(k)) optInt(k) else null
fun JSONObject.optDoubleOrNull(k: String): Double? = if (has(k) && !isNull(k)) optDouble(k).takeUnless { it.isNaN() } else null
