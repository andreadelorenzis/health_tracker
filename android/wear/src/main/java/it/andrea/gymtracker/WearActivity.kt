package it.andrea.gymtracker

import android.app.RemoteInput
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.pager.PagerState
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.rotary.onRotaryScrollEvent
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.wear.compose.foundation.lazy.ScalingLazyColumn
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Picker
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import androidx.wear.compose.material.curvedText
import androidx.wear.compose.material.rememberPickerState
import androidx.wear.input.RemoteInputIntentHelper
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.time.Instant

private val ACCENT = Color(0xFFFF7A33)
private val ACCENT_DARK = Color(0xFFB8420F)
private val DONE = Color(0xFF5FA8A0)
private val HEART = Color(0xFFFF5A5F)
private val SURFACE = Color(0xFF1F2124)
private val SURFACE_2 = Color(0xFF2C2F33)
private val MUTED = Color(0xFF9AA0A6)

/** Schermate sopra le pagine dell'allenamento. */
private sealed interface Overlay {
    data class SetsWheel(val ex: Int) : Overlay
    data class ValuesWheel(val ex: Int) : Overlay
    data class Detail(val ex: Int) : Overlay
    data object AddExercise : Overlay
}

/**
 * App dell'orologio: allenamento al polso.
 * Pagine a scatto: riepilogo (sopra) · esercizio attivo (all'avvio) · esercizi successivi · aggiungi esercizio.
 * Indietro mette in pausa: Riprendi o Termina, come per la corsa.
 * I programmi arrivano dal telefono (HealthSync); ogni modifica torna al telefono, che la salva sul server.
 */
class WearActivity : ComponentActivity() {
    // battito e notifica dell'attività in corso: appena concessi, il servizio riparte e li usa
    private val askPermissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (Store(this).active() != null) WorkoutService.start(this)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val needed = buildList {
            add(WorkoutService.HEART_RATE_PERMISSION)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) add(android.Manifest.permission.POST_NOTIFICATIONS)
        }.filter { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }
        if (needed.isNotEmpty()) askPermissions.launch(needed.toTypedArray())
        setContent { MaterialTheme { WearApp() } }
    }
}

@Composable
private fun WearApp() {
    val ctx = LocalContext.current
    val store = remember { Store(ctx) }
    val version by Store.version.collectAsState()
    LaunchedEffect(Unit) {
        launch(Dispatchers.IO) { WearLink.hello(ctx) }
        if (store.active() != null) WorkoutService.start(ctx)
    }
    val active = remember(version) { store.active() }
    if (active != null) Workout(store, active, version)
    else Home(store, version) { t ->
        store.save(Plan.start(t))
        WorkoutService.start(ctx)
    }
}

// ---------- persistenza: ogni modifica si salva e parte verso il telefono ----------

private fun persist(ctx: android.content.Context, store: Store, s: JSONObject) {
    store.save(s)
    val text = s.toString()
    val id = s.getString("id")
    CoroutineScope(Dispatchers.IO).launch {
        if (WearLink.send(ctx, WearLink.SESSION, text) > 0) store.markSynced(id, text)
    }
}

private fun JSONObject.setsList(): List<JSONObject> = Plan.sets(this).let { a -> (0 until a.length()).map { a.getJSONObject(it) } }

// ---------- home ----------

@Composable
private fun Home(store: Store, version: Int, start: (JSONObject?) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val templates = remember(version) { store.templates() }
    val pending = remember(version) { store.unsynced().size }
    val state = rememberScalingLazyListState()
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { runCatching { focus.requestFocus() } }
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        ScalingLazyColumn(Modifier.fillMaxSize().focusRequester(focus), state = state,
            contentPadding = PaddingValues(top = 36.dp, bottom = 40.dp, start = 10.dp, end = 10.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            item { Text("Si comincia?", fontSize = 13.sp, color = MUTED) }
            templates.forEachIndexed { n, t ->
                item {
                    val names = (0 until (t.optJSONArray("blocks")?.length() ?: 0)).flatMap { b ->
                        val exs = t.getJSONArray("blocks").getJSONObject(b).getJSONArray("exercises")
                        (0 until exs.length()).map { exs.getJSONObject(it).optString("name") }
                    }
                    ProgramCard(t.optString("name"), "${t.optInt("exercise_count")} esercizi · ${t.optInt("set_count")} serie",
                        names.take(3).joinToString(" · "), highlight = n == 0) { start(t) }
                }
            }
            item {
                Box(Modifier.fillMaxWidth().border(1.5.dp, SURFACE_2, RoundedCornerShape(22.dp)).clickable { start(null) }
                    .padding(horizontal = 16.dp, vertical = 12.dp), contentAlignment = Alignment.Center) {
                    Text("＋ Allenamento libero", fontWeight = FontWeight.Bold, fontSize = 14.sp)
                }
            }
            if (templates.isEmpty()) item { Small("Nessun programma: crealo dalla dashboard") }
            item {
                Text("↻ Aggiorna dal telefono", fontSize = 12.sp, color = ACCENT,
                    modifier = Modifier.clickable { scope.launch(Dispatchers.IO) { WearLink.hello(ctx) } }.padding(8.dp))
            }
            if (pending > 0) item { Small("$pending allenamenti da inviare al telefono") }
            if (store.info.isNotBlank()) item { Small(store.info) }
        }
        TimeText()
    }
}

@Composable
private fun ProgramCard(name: String, sub: String, preview: String, highlight: Boolean, onClick: () -> Unit) {
    val bg = if (highlight) Brush.linearGradient(listOf(ACCENT, ACCENT_DARK)) else Brush.linearGradient(listOf(SURFACE_2, SURFACE))
    Column(Modifier.fillMaxWidth().background(bg, RoundedCornerShape(22.dp)).clickable(onClick = onClick)
        .padding(horizontal = 16.dp, vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Text(name, fontWeight = FontWeight.Bold, fontSize = 16.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, color = Color.White)
        Text(sub, fontSize = 12.sp, color = if (highlight) Color.White.copy(alpha = 0.85f) else MUTED)
        if (preview.isNotBlank()) Text(preview, fontSize = 11.sp, maxLines = 1, overflow = TextOverflow.Ellipsis,
            color = if (highlight) Color.White.copy(alpha = 0.7f) else MUTED.copy(alpha = 0.8f))
    }
}

// ---------- allenamento ----------

@Composable
private fun Workout(store: Store, s: JSONObject, version: Int) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var overlay by remember { mutableStateOf<Overlay?>(null) }
    val paused = Plan.paused(s)
    fun save() = persist(ctx, store, s)

    val c = Plan.cur(s)
    val n = Plan.exercises(s).length()
    // pagine: 0 riepilogo · 1 esercizio attivo · poi gli esercizi da fare · ultima: aggiungi
    val upcoming = remember(version) { (0 until n).filter { it != c && !Plan.finished(Plan.ex(s, it)) } }
    val pageCount = 2 + upcoming.size + 1
    val pager = rememberPagerState(initialPage = 1) { pageCount }

    // tornando sull'app (dalla home o dal quadrante) si riparte dall'esercizio attivo
    LifecycleResumeEffect(Unit) {
        scope.launch { pager.scrollToPage(1) }
        onPauseOrDispose { }
    }
    LaunchedEffect(c) { if (pager.currentPage != 1) pager.animateScrollToPage(1) }

    BackHandler(enabled = overlay != null) { overlay = null }
    BackHandler(enabled = overlay == null && !paused) { Plan.pause(s); save() }

    when (val o = overlay) {
        is Overlay.SetsWheel -> SetsWheel(Plan.ex(s, o.ex)) { count -> if (count != null) { Plan.setCount(Plan.ex(s, o.ex), count); save() }; overlay = null }
        is Overlay.ValuesWheel -> {
            val e = Plan.ex(s, o.ex)
            val from = Plan.activeSet(e).coerceAtLeast(0)
            ValuesWheel(e, from) { reps, kg ->
                if (reps != null) {
                    val ref = e.setsList().getOrNull(from)
                    Plan.applyFrom(e, from, if (ref != null && Plan.timed(ref)) "duration_s" else "reps", reps)
                    Plan.applyFrom(e, from, "weight_kg", kg)
                    save()
                }
                overlay = null
            }
        }
        is Overlay.Detail -> Detail(Plan.ex(s, o.ex)) { overlay = null }
        Overlay.AddExercise -> ExercisePicker(store) { id, name, cat ->
            if (id != null) { Plan.addExercise(s, id, name, cat == "stretching"); save() }
            overlay = null
        }
        null -> Box(Modifier.fillMaxSize().background(Color.Black)) {
            PagerWithCrown(pager, pageCount) { page ->
                when {
                    page == 0 -> SummaryPage(s, c) { overlay = Overlay.Detail(it) }
                    page == 1 -> ActivePage(s, c, onChange = ::save, onSets = { overlay = Overlay.SetsWheel(it) },
                        onValues = { overlay = Overlay.ValuesWheel(it) }, onAdd = { overlay = Overlay.AddExercise })
                    page == pageCount - 1 -> AddPage { overlay = Overlay.AddExercise }
                    else -> upcoming.getOrNull(page - 2)?.let { i ->
                        UpcomingPage(s, i, onSets = { overlay = Overlay.SetsWheel(i) }, onValues = { overlay = Overlay.ValuesWheel(i) })
                    }
                }
            }
            PageDots(pager.currentPage, pageCount)
            StatusBar(s)
            if (paused) PauseOverlay(
                onResume = { Plan.resumeWorkout(s); save() },
                onEnd = {
                    Plan.resumeWorkout(s)
                    Plan.finish(s, null, s.optString("notes"))
                    save()
                    WorkoutService.stop(ctx)
                    store.info = "Allenamento salvato: lo invio al server tramite il telefono"
                })
        }
    }
}

/** Battito e durata, sempre visibili, curvi lungo il bordo in alto. */
@Composable
private fun StatusBar(s: JSONObject) {
    val hr by WorkoutService.heartRate.collectAsState()
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { delay(1000); now = System.currentTimeMillis() } }
    val elapsed = clock(Plan.elapsedMs(s, now) / 1000)
    TimeText(
        startCurvedContent = { curvedText("${hr ?: "--"} bpm", color = HEART) },
        endCurvedContent = { curvedText(elapsed, color = ACCENT) },
    )
}

/** Pagine a scatto; la corona/ghiera gira una pagina alla volta. */
@Composable
private fun PagerWithCrown(pager: PagerState, pageCount: Int, page: @Composable (Int) -> Unit) {
    val scope = rememberCoroutineScope()
    val focus = remember { FocusRequester() }
    var acc by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) { runCatching { focus.requestFocus() } }
    VerticalPager(state = pager, modifier = Modifier.fillMaxSize().onRotaryScrollEvent { ev ->
        acc += ev.verticalScrollPixels
        if (acc > 80 || acc < -80) {
            val target = (pager.currentPage + if (acc > 0) 1 else -1).coerceIn(0, pageCount - 1)
            acc = 0f
            scope.launch { pager.animateScrollToPage(target) }
        }
        true
    }.focusRequester(focus).focusable()) { p ->
        Box(Modifier.fillMaxSize().padding(top = 30.dp, bottom = 8.dp), contentAlignment = Alignment.Center) { page(p) }
    }
}

@Composable
private fun PageDots(current: Int, count: Int) {
    Box(Modifier.fillMaxSize().padding(end = 4.dp), contentAlignment = Alignment.CenterEnd) {
        Column(verticalArrangement = Arrangement.spacedBy(4.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            repeat(count) { i ->
                Box(Modifier.size(if (i == current) 7.dp else 4.dp).background(if (i == current) ACCENT else Color(0xFF5F6368), CircleShape))
            }
        }
    }
}

/** Esercizio attivo: serie, valori, completa / annulla / prossimo esercizio. */
@Composable
private fun ActivePage(s: JSONObject, c: Int, onChange: () -> Unit, onSets: (Int) -> Unit, onValues: (Int) -> Unit, onAdd: () -> Unit) {
    val ctx = LocalContext.current
    if (c < 0) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(20.dp)) {
            val empty = Plan.exercises(s).length() == 0
            Text(if (empty) "🏋️" else "💪", fontSize = 30.sp)
            Text(if (empty) "Aggiungi il primo esercizio" else "Esercizi finiti", fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
            RoundIcon("+", 52, ACCENT, onClick = onAdd)
            if (!empty) Small("Indietro per terminare")
        }
        return
    }
    val e = Plan.ex(s, c)
    val sets = e.setsList()
    val active = Plan.activeSet(e)
    var setStart by remember(c, active) { mutableLongStateOf(System.currentTimeMillis()) }
    val normal = sets.count { it.optString("set_type") != "warmup" }
    Column(Modifier.fillMaxWidth().padding(horizontal = 22.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(5.dp)) {
        if (Plan.grouped(e)) Text(if (e.optString("block_kind") == "superset") "SUPERSERIE" else "CIRCUITO", fontSize = 10.sp, color = ACCENT, letterSpacing = 1.sp)
        Text(e.optString("name"), fontWeight = FontWeight.Bold, fontSize = 16.sp, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis, lineHeight = 18.sp)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            val label = when {
                active < 0 -> "Serie finite"
                sets[active].optString("set_type") == "warmup" -> "Riscaldamento"
                else -> "Serie ${sets.take(active + 1).count { it.optString("set_type") != "warmup" }} di $normal"
            }
            Text(label, fontSize = 13.sp, color = if (active < 0) DONE else MUTED)
            MiniButton("✎") { onSets(c) }
        }
        if (active >= 0) ValuesPill(sets[active]) { onValues(c) }
        Spacer(Modifier.height(2.dp))
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            RoundIcon("↶", 38, SURFACE_2) { if (Plan.undoLast(s)) onChange() }
            if (active >= 0) RoundIcon("✓", 64, ACCENT) {
                val end = System.currentTimeMillis()
                val st = sets[active]
                Plan.completeSet(s, c, active, Instant.ofEpochMilli(end), Instant.ofEpochMilli(setStart))
                WorkoutService.hrBetween(setStart, end)?.let { (avg, max) -> st.put("hr_avg", Math.round(avg * 10) / 10.0).put("hr_max", max) }
                ctx.getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createOneShot(60, VibrationEffect.DEFAULT_AMPLITUDE))
                setStart = end
                onChange()
            } else RoundIcon("»", 64, ACCENT) { Plan.completeExercise(s); onChange() }
            RoundIcon("»", 38, SURFACE_2, enabled = active >= 0) { Plan.completeExercise(s); onChange() }
        }
    }
}

/** Ripetizioni × kg della serie: tocco per cambiarli con le rotelle. */
@Composable
private fun ValuesPill(st: JSONObject, onClick: () -> Unit) {
    val timed = Plan.timed(st)
    val v1 = Plan.value(st, if (timed) "duration_s" else "reps")?.let { Plan.fmt(it) } ?: "–"
    val v2 = Plan.value(st, "weight_kg")?.let { Plan.fmt(it) }
    Row(Modifier.background(SURFACE, RoundedCornerShape(16.dp)).clickable(onClick = onClick).padding(horizontal = 14.dp, vertical = 4.dp),
        verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(3.dp)) {
        Text(v1, fontSize = 24.sp, fontWeight = FontWeight.Bold)
        Text(if (timed) "s" else "rip", fontSize = 11.sp, color = MUTED, modifier = Modifier.padding(bottom = 4.dp))
        if (v2 != null) {
            Text(" × ", fontSize = 16.sp, color = MUTED, modifier = Modifier.padding(bottom = 2.dp))
            Text(v2, fontSize = 24.sp, fontWeight = FontWeight.Bold)
            Text("kg", fontSize = 11.sp, color = MUTED, modifier = Modifier.padding(bottom = 4.dp))
        }
    }
}

/** Esercizio successivo: si imposta (serie, ripetizioni, kg), ma si completa solo quando diventa quello attivo. */
@Composable
private fun UpcomingPage(s: JSONObject, i: Int, onSets: () -> Unit, onValues: () -> Unit) {
    val e = Plan.ex(s, i)
    val sets = e.setsList()
    val ref = sets.getOrNull(Plan.activeSet(e)) ?: sets.lastOrNull()
    Column(Modifier.fillMaxWidth().padding(horizontal = 22.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("DOPO", fontSize = 10.sp, color = MUTED, letterSpacing = 1.sp)
        Text(e.optString("name"), fontWeight = FontWeight.Bold, fontSize = 16.sp, textAlign = TextAlign.Center, maxLines = 2,
            overflow = TextOverflow.Ellipsis, modifier = Modifier.alpha(0.9f))
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("${sets.size} serie", fontSize = 13.sp, color = MUTED)
            MiniButton("✎", onSets)
        }
        if (ref != null) ValuesPill(ref, onValues)
    }
}

@Composable
private fun AddPage(onAdd: () -> Unit) {
    Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
        RoundIcon("+", 64, ACCENT, onClick = onAdd)
        Text("Aggiungi esercizio", fontSize = 13.sp, color = MUTED)
    }
}

/** Riepilogo: tutti gli esercizi, con l'attivo e i completati in evidenza. Tocco per il dettaglio. */
@Composable
private fun SummaryPage(s: JSONObject, c: Int, onOpen: (Int) -> Unit) {
    val n = Plan.exercises(s).length()
    val all = (0 until n).flatMap { Plan.ex(s, it).setsList() }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(start = 18.dp, end = 18.dp, top = 6.dp, bottom = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(5.dp)) {
        Text("${all.count { it.optString("status") == "done" }}/${all.size} serie", fontSize = 12.sp, color = MUTED)
        if (n == 0) Small("Ancora nessun esercizio")
        for (i in 0 until n) {
            val e = Plan.ex(s, i)
            val sets = e.setsList()
            val done = Plan.finished(e)
            val isCur = i == c
            Row(Modifier.fillMaxWidth().background(if (isCur) Color(0xFF3A2416) else SURFACE, RoundedCornerShape(14.dp))
                .then(if (isCur) Modifier.border(1.dp, ACCENT, RoundedCornerShape(14.dp)) else Modifier)
                .clickable { onOpen(i) }.padding(horizontal = 10.dp, vertical = 7.dp),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Box(Modifier.size(20.dp).background(if (done) DONE else if (isCur) ACCENT else SURFACE_2, CircleShape), contentAlignment = Alignment.Center) {
                    Text(if (done) "✓" else if (isCur) "▶" else "${i + 1}", fontSize = 10.sp, fontWeight = FontWeight.Bold, color = Color.White)
                }
                Text(e.optString("name"), fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).alpha(if (done) 0.7f else 1f))
                Text("${sets.count { it.optString("status") == "done" }}/${sets.size}", fontSize = 11.sp, color = MUTED)
            }
        }
    }
}

/** Dettaglio di un esercizio: serie, ripetizioni, peso. */
@Composable
private fun Detail(e: JSONObject, back: () -> Unit) {
    val sets = e.setsList()
    Column(Modifier.fillMaxSize().background(Color.Black).verticalScroll(rememberScrollState()).padding(horizontal = 20.dp, vertical = 30.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(5.dp)) {
        Text(e.optString("name"), fontWeight = FontWeight.Bold, fontSize = 15.sp, textAlign = TextAlign.Center)
        var number = 0
        sets.forEach { st ->
            val warm = st.optString("set_type") == "warmup"
            if (!warm) number++
            val status = st.optString("status")
            val timed = Plan.timed(st)
            val v1 = Plan.value(st, if (timed) "duration_s" else "reps")?.let { Plan.fmt(it) + if (timed) " s" else "" } ?: "–"
            val v2 = Plan.value(st, "weight_kg")?.let { "${Plan.fmt(it)} kg" }
            Row(Modifier.fillMaxWidth().background(SURFACE, RoundedCornerShape(12.dp)).padding(horizontal = 10.dp, vertical = 6.dp)
                .alpha(if (status == "skipped") 0.45f else 1f),
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Box(Modifier.size(20.dp).background(if (status == "done") DONE else SURFACE_2, CircleShape), contentAlignment = Alignment.Center) {
                    Text(if (status == "done") "✓" else if (warm) "R" else "$number", fontSize = 10.sp, fontWeight = FontWeight.Bold, color = Color.White)
                }
                Text(listOfNotNull(v1, v2).joinToString(" × "), fontSize = 14.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                st.optIntOrNull("hr_avg")?.let { Text("♥$it", fontSize = 10.sp, color = HEART) }
            }
        }
        Text("Indietro", fontSize = 12.sp, color = ACCENT, modifier = Modifier.clickable(onClick = back).padding(8.dp))
    }
}

/** Rotella per il numero di serie. */
@Composable
private fun SetsWheel(e: JSONObject, done: (Int?) -> Unit) {
    val count = e.setsList().size.coerceAtLeast(1)
    val state = rememberPickerState(initialNumberOfOptions = 20, initiallySelectedOption = (count - 1).coerceIn(0, 19))
    Column(Modifier.fillMaxSize().background(Color.Black).padding(top = 28.dp, bottom = 16.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.SpaceBetween) {
        Text("Serie", fontSize = 13.sp, color = MUTED)
        Picker(state = state, contentDescription = "Numero di serie", modifier = Modifier.size(width = 90.dp, height = 120.dp)) { i ->
            Text("${i + 1}", fontSize = 30.sp, fontWeight = FontWeight.Bold, color = if (i == state.selectedOption) Color.White else MUTED)
        }
        RoundIcon("✓", 46, ACCENT) { done(state.selectedOption + 1) }
    }
}

/** Rotelle per ripetizioni (o secondi) e kg, dalla serie attiva in poi. */
@Composable
private fun ValuesWheel(e: JSONObject, from: Int, done: (Double?, Double?) -> Unit) {
    val ref = e.setsList().getOrNull(from) ?: e.setsList().lastOrNull() ?: JSONObject()
    val timed = Plan.timed(ref)
    val step1 = if (timed) 5 else 1
    val max1 = if (timed) 120 else 100                                // 0..600 s o 0..100 ripetizioni
    val v1 = ((Plan.value(ref, if (timed) "duration_s" else "reps") ?: if (timed) 30.0 else 10.0) / step1).toInt().coerceIn(0, max1)
    val kgOptions = 501                                                // 0..250 kg a passi di 0,5
    val v2 = ((Plan.value(ref, "weight_kg") ?: 0.0) * 2).toInt().coerceIn(0, kgOptions - 1)
    val p1 = rememberPickerState(initialNumberOfOptions = max1 + 1, initiallySelectedOption = v1)
    val p2 = rememberPickerState(initialNumberOfOptions = kgOptions, initiallySelectedOption = v2)
    Column(Modifier.fillMaxSize().background(Color.Black).padding(top = 26.dp, bottom = 14.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.SpaceBetween) {
        Text(if (from > 0) "Da questa serie in poi" else "Tutte le serie", fontSize = 11.sp, color = MUTED)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Picker(state = p1, contentDescription = if (timed) "Secondi" else "Ripetizioni", modifier = Modifier.size(width = 70.dp, height = 110.dp)) { i ->
                    Text("${i * step1}", fontSize = 26.sp, fontWeight = FontWeight.Bold, color = if (i == p1.selectedOption) Color.White else MUTED)
                }
                Text(if (timed) "sec" else "rip", fontSize = 10.sp, color = MUTED)
            }
            Text("×", fontSize = 18.sp, color = MUTED)
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Picker(state = p2, contentDescription = "Chili", modifier = Modifier.size(width = 90.dp, height = 110.dp)) { i ->
                    Text(Plan.fmt(i / 2.0), fontSize = 26.sp, fontWeight = FontWeight.Bold, color = if (i == p2.selectedOption) Color.White else MUTED)
                }
                Text("kg", fontSize = 10.sp, color = MUTED)
            }
        }
        RoundIcon("✓", 46, ACCENT) { done((p1.selectedOption * step1).toDouble(), (p2.selectedOption / 2.0).takeIf { it > 0 }) }
    }
}

/** Scelta dell'esercizio: quelli usati di recente, oppure la ricerca con la tastiera. */
@Composable
private fun ExercisePicker(store: Store, done: (String?, String, String) -> Unit) {
    var query by remember { mutableStateOf("") }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.StartActivityForResult()) { r ->
        r.data?.let { RemoteInput.getResultsFromIntent(it)?.getCharSequence("q")?.toString() }?.let { query = it }
    }
    val results = remember(query) {
        if (query.isBlank()) store.recentExercises().map { Triple(it.first, it.second, "") }
        else store.search(query).map { Triple(it.optString("i"), it.optString("n"), it.optString("c")) }
    }
    val state = rememberScalingLazyListState()
    ScalingLazyColumn(Modifier.fillMaxSize().background(Color.Black), state = state,
        contentPadding = PaddingValues(top = 30.dp, bottom = 40.dp, start = 10.dp, end = 10.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        item {
            Box(Modifier.fillMaxWidth().background(Brush.linearGradient(listOf(ACCENT, ACCENT_DARK)), RoundedCornerShape(22.dp)).clickable {
                val intent = RemoteInputIntentHelper.createActionRemoteInputIntent()
                RemoteInputIntentHelper.putRemoteInputsExtra(intent, listOf(RemoteInput.Builder("q").setLabel("Cerca esercizio").build()))
                launcher.launch(intent)
            }.padding(12.dp), contentAlignment = Alignment.Center) {
                Text(if (query.isBlank()) "🔎 Cerca" else "🔎 «$query»", fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        if (query.isBlank() && results.isNotEmpty()) item { Small("Usati di recente") }
        if (results.isEmpty()) item {
            Small(when {
                query.isBlank() -> "Cerca un esercizio per nome"
                store.exercises().isEmpty() -> "Libreria non ancora scaricata: apri l'app con il telefono vicino"
                else -> "Nessun esercizio trovato"
            })
        }
        results.forEach { (id, name, cat) ->
            item {
                Box(Modifier.fillMaxWidth().background(SURFACE, RoundedCornerShape(18.dp)).clickable { done(id, name, cat) }
                    .padding(horizontal = 14.dp, vertical = 10.dp)) {
                    Text(name, fontSize = 13.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
                }
            }
        }
        item { Text("Annulla", fontSize = 12.sp, color = ACCENT, modifier = Modifier.clickable { done(null, "", "") }.padding(8.dp)) }
    }
}

/** Pausa (tasto indietro): Riprendi o Termina. */
@Composable
private fun PauseOverlay(onResume: () -> Unit, onEnd: () -> Unit) {
    Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.92f)).clickable(enabled = true, onClick = {}), contentAlignment = Alignment.Center) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("In pausa", fontSize = 14.sp, color = MUTED)
            Row(horizontalArrangement = Arrangement.spacedBy(18.dp)) {
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    RoundIcon("■", 58, Color(0xFFB3261E), onClick = onEnd)
                    Text("Termina", fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp))
                }
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    RoundIcon("▶", 58, ACCENT, onClick = onResume)
                    Text("Riprendi", fontSize = 12.sp, modifier = Modifier.padding(top = 4.dp))
                }
            }
        }
    }
}

// ---------- componenti ----------

@Composable
private fun RoundIcon(text: String, sizeDp: Int, color: Color, enabled: Boolean = true, onClick: () -> Unit) {
    Box(Modifier.size(sizeDp.dp).alpha(if (enabled) 1f else 0.35f).background(color, CircleShape)
        .clickable(enabled = enabled, onClick = onClick), contentAlignment = Alignment.Center) {
        Text(text, fontSize = (sizeDp * 0.42f).sp, fontWeight = FontWeight.Bold, color = Color.White)
    }
}

@Composable
private fun MiniButton(text: String, onClick: () -> Unit) {
    Box(Modifier.size(26.dp).background(SURFACE_2, CircleShape).clickable(onClick = onClick), contentAlignment = Alignment.Center) {
        Text(text, fontSize = 12.sp)
    }
}

@Composable
private fun Small(text: String) = Text(text, fontSize = 11.sp, color = MUTED, textAlign = TextAlign.Center)

private fun clock(seconds: Long): String {
    val s = seconds.coerceAtLeast(0)
    return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s % 3600 / 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
}
