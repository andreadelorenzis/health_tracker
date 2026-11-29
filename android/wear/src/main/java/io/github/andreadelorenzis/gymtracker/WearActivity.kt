package io.github.andreadelorenzis.gymtracker

import android.app.Activity
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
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
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.pager.PagerState
import androidx.compose.foundation.pager.VerticalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Settings
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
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
import androidx.wear.compose.foundation.lazy.ScalingLazyListScope
import androidx.wear.compose.foundation.lazy.rememberScalingLazyListState
import androidx.wear.compose.material.Icon
import androidx.wear.compose.material.MaterialTheme
import androidx.wear.compose.material.Picker
import androidx.wear.compose.material.Text
import androidx.wear.compose.material.TimeText
import androidx.wear.compose.material.curvedText
import androidx.wear.compose.material.rememberPickerState
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.time.Instant
import kotlin.math.roundToInt

private val ACCENT = Color(0xFFFF7A33)
private val ACCENT_DARK = Color(0xFFB8420F)
private val DONE = Color(0xFF5FA8A0)
private val HEART = Color(0xFFFF5A5F)
private val SURFACE = Color(0xFF1F2124)
private val SURFACE_2 = Color(0xFF2C2F33)
private val MUTED = Color(0xFF9AA0A6)
/** Colori delle zone Z1-Z5 (indice 0 = sotto la zona 1). */
private val ZONE_COLORS = listOf(Color(0xFFBDC1C6), Color(0xFF8AB4F8), Color(0xFF34A853), Color(0xFFFBBC04), Color(0xFFFA7B17), Color(0xFFEA4335))

/** Schermate fuori dall'allenamento. */
private sealed interface Screen {
    data object Home : Screen
    data class Program(val id: Int) : Screen
    data class Goals(val id: Int) : Screen
    data class Settings(val id: Int) : Screen
    data object History : Screen
    data class HistoryItem(val id: String) : Screen
}

/** Schermate sopra le pagine dell'allenamento. */
private sealed interface Overlay {
    data class Edit(val ex: Int) : Overlay
    data class Detail(val ex: Int) : Overlay
}

/**
 * App dell'orologio: allenamento al polso.
 * - Home: i programmi (arrivano dal telefono); toccandone uno: ▶ avvia, obiettivi (serie, ripetizioni, kg solo su
 *   questo orologio), impostazioni.
 * - Allenamento, pagine a scatto: riepilogo (in cima) · dati (durata, battito con zona, calorie) · esercizio attivo
 *   (all'avvio) · esercizi successivi.
 *   Indietro mette in pausa: Riprendi o Termina, come per la corsa. Termina apre il riepilogo dell'allenamento.
 * Gli esercizi si decidono nel builder della dashboard: sull'orologio si cambiano solo serie, ripetizioni e kg,
 * e al telefono va solo l'allenamento registrato.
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
            add(android.Manifest.permission.ACTIVITY_RECOGNITION)   // calorie di Health Services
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
    var screen by remember { mutableStateOf<Screen>(Screen.Home) }
    LaunchedEffect(Unit) { if (store.active() != null) WorkoutService.start(ctx) }
    // a ogni ritorno sull'app (non solo all'avvio) si chiede al telefono se c'è un allenamento in corso sul server
    LifecycleResumeEffect(Unit) {
        val job = CoroutineScope(Dispatchers.IO).launch { WearLink.hello(ctx) }
        onPauseOrDispose { job.cancel() }
    }
    val active = remember(version) { store.active() }
    val summary = remember(version) { store.summary() }

    // schermo acceso durante l'allenamento (se scelto nelle impostazioni)
    val keepOn = active != null && store.keepScreenOn
    DisposableEffect(keepOn) {
        val w = (ctx as? Activity)?.window
        if (keepOn) w?.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) else w?.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        onDispose { }
    }

    when {
        active != null -> Workout(store, active, version)
        summary != null -> FinishSummary(store, summary) { store.closeSummary(); screen = Screen.Home }
        else -> {
            BackHandler(enabled = screen != Screen.Home) {
                screen = when (val s = screen) {
                    is Screen.Goals -> Screen.Program(s.id); is Screen.Settings -> Screen.Program(s.id)
                    is Screen.HistoryItem -> Screen.History; else -> Screen.Home
                }
            }
            when (val s = screen) {
                Screen.Home -> Home(store, version, onHistory = { screen = Screen.History }) { screen = Screen.Program(it) }
                Screen.History -> History(store, version) { screen = Screen.HistoryItem(it) }
                is Screen.HistoryItem -> store.history().firstOrNull { it.optString("id") == s.id }?.let { h ->
                    HistoryDetail(store, h) { screen = Screen.History }
                } ?: run { screen = Screen.History }
                is Screen.Program -> store.template(s.id)?.let { t ->
                    ProgramPage(store, t, version,
                        onPlay = {
                            store.save(Plan.start(store.effective(t)))
                            WorkoutService.start(ctx)
                            screen = Screen.Home
                        },
                        onGoals = { screen = Screen.Goals(s.id) },
                        onSettings = { screen = Screen.Settings(s.id) })
                } ?: run { screen = Screen.Home }
                is Screen.Goals -> store.template(s.id)?.let { t -> Goals(store, t, version) } ?: run { screen = Screen.Home }
                is Screen.Settings -> Settings(store, version)
            }
        }
    }
}

// ---------- persistenza: ogni modifica si salva e parte verso il telefono ----------

private fun persist(ctx: android.content.Context, store: Store, s: JSONObject) {
    store.save(s)                                   // prima sul disco dell'orologio: resta anche se l'app si chiude
    val copy = JSONObject(s.toString())
    CoroutineScope(Dispatchers.IO).launch { WearLink.push(ctx, store, copy) }   // se il telefono non c'è, riprova più tardi
}

private fun JSONObject.setsList(): List<JSONObject> = Plan.sets(this).let { a -> (0 until a.length()).map { a.getJSONObject(it) } }

private fun templateExercises(t: JSONObject): List<JSONObject> = (0 until (t.optJSONArray("blocks")?.length() ?: 0)).flatMap { b ->
    val exs = t.getJSONArray("blocks").getJSONObject(b).getJSONArray("exercises")
    (0 until exs.length()).map { exs.getJSONObject(it) }
}

/** "8 rip × 70 kg" (o "30 s"): il fatto per le serie completate, altrimenti l'obiettivo. */
private fun setText(st: JSONObject): String {
    val timed = Plan.timed(st)
    val v1 = Plan.value(st, if (timed) "duration_s" else "reps")?.let { Plan.fmt(it) + if (timed) " s" else " rip" } ?: "–"
    val v2 = Plan.value(st, "weight_kg")?.let { "${Plan.fmt(it)} kg" }
    return listOfNotNull(v1, v2).joinToString(" × ")
}

// ---------- home, programma, obiettivi, impostazioni ----------

/** Lista con scorrimento a ghiera e il tempo in alto. */
@Composable
private fun WatchList(content: ScalingLazyListScope.() -> Unit) {
    val state = rememberScalingLazyListState()
    val focus = remember { FocusRequester() }
    LaunchedEffect(Unit) { runCatching { focus.requestFocus() } }
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        ScalingLazyColumn(Modifier.fillMaxSize().focusRequester(focus), state = state,
            contentPadding = PaddingValues(top = 36.dp, bottom = 40.dp, start = 10.dp, end = 10.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp), horizontalAlignment = Alignment.CenterHorizontally, content = content)
        TimeText()
    }
}

@Composable
private fun Home(store: Store, version: Int, onHistory: () -> Unit, open: (Int) -> Unit) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val templates = remember(version) { store.templates().filter { templateExercises(it).isNotEmpty() } }
    val pending = remember(version) { store.unsynced().size }
    val offer = remember(version) { store.offer() }
    var resuming by remember { mutableStateOf(false) }
    WatchList {
        item { Text(if (offer != null) "Allenamento in corso" else "Si comincia?", fontSize = 13.sp, color = MUTED) }
        offer?.let { o ->
            item {
                ProgramCard("▶ Continua", o.optString("name"), if (resuming) "Collegamento al telefono…" else resumeLabel(o), highlight = true) {
                    if (resuming) return@ProgramCard
                    resuming = true
                    scope.launch(Dispatchers.IO) {
                        // si chiede la versione aggiornata (la dashboard può essere andata avanti); se il telefono non
                        // risponde entro pochi secondi si riprende dall'ultima copia ricevuta
                        store.resumeAt = System.currentTimeMillis()
                        WearLink.hello(ctx)
                        delay(8000)
                        if (store.active() == null) store.offer()?.let { resumeFromServer(ctx, store, it) }
                        resuming = false
                    }
                }
            }
        }
        templates.forEachIndexed { n, t ->
            item {
                ProgramCard(t.optString("name"), exercisesLabel(templateExercises(t).size),
                    templateExercises(t).take(3).joinToString(" · ") { it.optString("name") }, highlight = n == 0 && offer == null) { open(t.optInt("id")) }
            }
        }
        if (templates.isEmpty()) item { Small("Nessun programma: crealo nella dashboard, poi apri l'app con il telefono vicino") }
        item { SettingRow("Storico allenamenti", "›", onHistory) }
        item {
            Text("↻ Aggiorna dal telefono", fontSize = 12.sp, color = ACCENT,
                modifier = Modifier.clickable { scope.launch(Dispatchers.IO) { WearLink.hello(ctx) } }.padding(8.dp))
        }
        if (pending > 0) item { Small("$pending allenamenti da inviare al telefono") }
        if (store.info.isNotBlank()) item { Small(store.info) }
    }
}

/** "Esercizio 3 di 6 · Panca piana": dove è arrivato l'allenamento da continuare. */
private fun resumeLabel(s: JSONObject): String {
    val c = JSONObject(s.toString()).also { Plan.initCur(it) }.let { Plan.cur(it) }
    val n = Plan.exercises(s).length()
    return if (c < 0) "Esercizi completati" else "Esercizio ${c + 1} di $n · ${Plan.ex(s, c).optString("name")}"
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

/** Pagina del programma: nome, numero di esercizi; obiettivi · ▶ · impostazioni. */
@Composable
private fun ProgramPage(store: Store, t: JSONObject, version: Int, onPlay: () -> Unit, onGoals: () -> Unit, onSettings: () -> Unit) {
    val count = templateExercises(t).size
    val custom = remember(version) { store.overrides(t.optInt("id")).length() > 0 }
    Box(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(Color(0xFF2A1A10), Color.Black)))) {
        Column(Modifier.fillMaxSize().padding(start = 12.dp, end = 12.dp, top = 40.dp, bottom = 26.dp),
            horizontalAlignment = Alignment.CenterHorizontally) {
            Spacer(Modifier.weight(1f))
            Text(t.optString("name"), fontWeight = FontWeight.Bold, fontSize = 18.sp, textAlign = TextAlign.Center, maxLines = 2,
                overflow = TextOverflow.Ellipsis, lineHeight = 21.sp)
            Text(exercisesLabel(count), fontSize = 13.sp, color = MUTED, modifier = Modifier.padding(top = 2.dp))
            if (custom) Text("obiettivi personalizzati", fontSize = 10.sp, color = ACCENT, modifier = Modifier.padding(top = 2.dp))
            Spacer(Modifier.weight(1f))
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                IconCircle(Icons.Filled.Edit, "Obiettivi", 40, SURFACE_2, onGoals)
                IconCircle(Icons.Filled.PlayArrow, "Avvia", 58, ACCENT, onPlay)
                IconCircle(Icons.Filled.Settings, "Impostazioni", 40, SURFACE_2, onSettings)
            }
        }
        TimeText()
    }
}

/** Obiettivi del programma, solo su questo orologio: serie, ripetizioni e kg di ogni esercizio. */
@Composable
private fun Goals(store: Store, t: JSONObject, version: Int) {
    val id = t.optInt("id")
    val keys = remember(t) { Plan.exerciseKeys(t) }
    var reset by remember { mutableIntStateOf(0) }
    val draft = remember(id, reset) { Plan.draft(store.effective(t)) }
    var editing by remember { mutableStateOf<Int?>(null) }
    var tick by remember { mutableIntStateOf(0) }
    val custom = remember(version) { store.overrides(id) }

    editing?.let { i ->
        ExerciseEditor(Plan.ex(draft, i), onChange = {
            val o = store.overrides(id)
            o.put(keys[i], Plan.templateSets(Plan.ex(draft, i)))
            store.saveOverrides(id, o)
            tick++
        }, onClose = { editing = null })
        return
    }
    WatchList {
        item { Text("Obiettivi", fontWeight = FontWeight.Bold, fontSize = 15.sp) }
        item { Small("Solo su questo orologio") }
        for (i in 0 until Plan.exercises(draft).length()) {
            val e = Plan.ex(draft, i)
            val sets = e.setsList()
            val ref = sets.firstOrNull { it.optString("set_type") != "warmup" } ?: sets.firstOrNull()
            item(key = "$i-$tick") {
                Column(Modifier.fillMaxWidth().background(SURFACE, RoundedCornerShape(18.dp))
                    .then(if (custom.has(keys[i])) Modifier.border(1.dp, ACCENT.copy(alpha = 0.6f), RoundedCornerShape(18.dp)) else Modifier)
                    .clickable { editing = i }.padding(horizontal = 14.dp, vertical = 8.dp)) {
                    Text(e.optString("name"), fontSize = 13.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text("${sets.size} serie" + (ref?.let { " · " + setText(it) } ?: ""), fontSize = 11.sp, color = MUTED)
                }
            }
        }
        if (custom.length() > 0) item {
            Text("↺ Ripristina il programma", fontSize = 12.sp, color = ACCENT,
                modifier = Modifier.clickable { store.saveOverrides(id, JSONObject()); reset++ }.padding(8.dp))
        }
    }
}

/** Impostazioni dell'app (valgono per tutti i programmi). */
@Composable
private fun Settings(store: Store, version: Int) {
    val alerts = listOf(0) + (150..190 step 5).toList()
    WatchList {
        item { Text("Impostazioni", fontWeight = FontWeight.Bold, fontSize = 15.sp) }
        item(key = "vib-$version") { SettingRow("Vibrazione a fine serie", if (store.vibrateOnSet) "Sì" else "No") { store.vibrateOnSet = !store.vibrateOnSet } }
        item(key = "screen-$version") { SettingRow("Schermo sempre acceso", if (store.keepScreenOn) "Sì" else "No") { store.keepScreenOn = !store.keepScreenOn } }
        item(key = "hr-$version") {
            SettingRow("Avviso battito alto", if (store.hrAlert == 0) "Spento" else "≥ ${store.hrAlert} bpm") {
                store.hrAlert = alerts[(alerts.indexOf(store.hrAlert) + 1) % alerts.size]
            }
        }
        item { Small("L'avviso vibra al massimo una volta al minuto. Valgono per tutti i programmi.") }
    }
}

@Composable
private fun SettingRow(label: String, value: String, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().background(SURFACE, RoundedCornerShape(18.dp)).clickable(onClick = onClick).padding(horizontal = 14.dp, vertical = 9.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(label, fontSize = 13.sp, modifier = Modifier.weight(1f))
        Text(value, fontSize = 12.sp, fontWeight = FontWeight.Bold, color = if (value == "No" || value == "Spento") MUTED else ACCENT)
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
    // pagine: 0 riepilogo · 1 dati · 2 esercizio attivo · poi gli esercizi da fare
    val upcoming = remember(version) { (0 until n).filter { it != c && !Plan.finished(Plan.ex(s, it)) } }
    val pageCount = ACTIVE_PAGE + 1 + upcoming.size
    val pager = rememberPagerState(initialPage = ACTIVE_PAGE) { pageCount }

    // tornando sull'app (dalla home o dal quadrante) si riparte dall'esercizio attivo
    LifecycleResumeEffect(Unit) {
        scope.launch { pager.scrollToPage(ACTIVE_PAGE) }
        onPauseOrDispose { }
    }
    LaunchedEffect(c) { if (pager.currentPage != ACTIVE_PAGE) pager.animateScrollToPage(ACTIVE_PAGE) }

    BackHandler(enabled = overlay != null) { overlay = null }
    BackHandler(enabled = overlay == null && !paused) { Plan.pause(s); save(); WorkoutService.setPaused(ctx, true) }

    when (val o = overlay) {
        is Overlay.Edit -> ExerciseEditor(Plan.ex(s, o.ex), onChange = ::save, onClose = { overlay = null })
        is Overlay.Detail -> Detail(Plan.ex(s, o.ex)) { overlay = null }
        null -> Box(Modifier.fillMaxSize().background(Color.Black)) {
            PagerWithCrown(pager, pageCount) { page ->
                when (page) {
                    0 -> SummaryPage(s, c) { overlay = Overlay.Detail(it) }
                    1 -> DataPage(store, s)
                    ACTIVE_PAGE -> ActivePage(store, s, c, onChange = ::save, onEdit = { overlay = Overlay.Edit(it) })
                    else -> upcoming.getOrNull(page - ACTIVE_PAGE - 1)?.let { i -> UpcomingPage(s, i) { overlay = Overlay.Edit(i) } }
                }
            }
            PageDots(pager.currentPage, pageCount)
            StatusBar(s)
            if (paused) PauseOverlay(
                onResume = { Plan.resumeWorkout(s); save(); WorkoutService.setPaused(ctx, false) },
                onEnd = {
                    Plan.resumeWorkout(s)
                    Plan.finish(s, null, s.optString("notes"))
                    WorkoutService.flushCalories(store, s.getString("id"))   // l'invio finale porta le calorie aggiornate
                    store.saveSummary(s)
                    save()
                    WorkoutService.stop(ctx)
                })
        }
    }
}

private const val ACTIVE_PAGE = 2

/**
 * Dati dell'allenamento come nell'app Allenamento di Samsung Health: durata senza pause, battito colorato per zona,
 * calorie, FC media e massima. Le zone usano la FC massima della dashboard (arriva dal telefono).
 */
@Composable
private fun DataPage(store: Store, s: JSONObject) {
    val hr by WorkoutService.heartRate.collectAsState()
    val kcal by WorkoutService.calories.collectAsState()
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { delay(1000); now = System.currentTimeMillis() } }
    val hrMax = remember { store.hrMax }
    // media e massimo dai punti salvati (uno ogni 5 s), riletti ogni 5 s
    val points = remember(now / 5000) { store.hr(s.optString("id")) }
    val zone = hr?.let { HrZones.of(it, hrMax) } ?: 0
    Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Text(clock(Plan.elapsedMs(s, now) / 1000), fontSize = 24.sp, fontWeight = FontWeight.Bold, color = ACCENT)
        Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("♥", fontSize = 16.sp, color = ZONE_COLORS[zone], modifier = Modifier.padding(bottom = 6.dp))
            Text(hr?.toString() ?: "--", fontSize = 34.sp, fontWeight = FontWeight.Bold, color = ZONE_COLORS[zone])
            Text(if (zone > 0) "bpm\nZ$zone" else "bpm", fontSize = 11.sp, color = MUTED, lineHeight = 12.sp, modifier = Modifier.padding(bottom = 6.dp))
        }
        ZoneBar(zone)
        Row(horizontalArrangement = Arrangement.spacedBy(14.dp), modifier = Modifier.padding(top = 4.dp)) {
            Stat(kcal?.roundToInt()?.toString() ?: "--", "kcal", ACCENT)
            Stat(points.takeIf { it.isNotEmpty() }?.map { it.second }?.average()?.roundToInt()?.toString() ?: "--", "media")
            Stat(points.maxOfOrNull { it.second }?.toString() ?: "--", "max")
        }
    }
}

/** Cinque segmenti colorati, quello della zona attuale più alto. */
@Composable
private fun ZoneBar(zone: Int) {
    Row(horizontalArrangement = Arrangement.spacedBy(3.dp), verticalAlignment = Alignment.CenterVertically) {
        for (z in 1..5) {
            Box(Modifier.size(width = 22.dp, height = if (z == zone) 8.dp else 4.dp)
                .alpha(if (z == zone || zone == 0) 1f else 0.45f)
                .background(ZONE_COLORS[z], RoundedCornerShape(3.dp)))
        }
    }
}

/** Tempo in ogni zona (riepilogo finale). */
@Composable
private fun ZoneTimes(points: List<Pair<Long, Int>>, hrMax: Int) {
    val t = HrZones.times(points, hrMax)
    val tot = t.sum().coerceAtLeast(1)
    Column(Modifier.fillMaxWidth().background(SURFACE, RoundedCornerShape(14.dp)).padding(10.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
        Text("Tempo nelle zone", fontSize = 10.sp, color = MUTED)
        for (z in 5 downTo 1) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("Z$z", fontSize = 10.sp, color = ZONE_COLORS[z], modifier = Modifier.size(width = 18.dp, height = 13.dp))
                Box(Modifier.weight(1f).height(6.dp).background(SURFACE_2, RoundedCornerShape(3.dp))) {
                    Box(Modifier.fillMaxWidth(t[z - 1].toFloat() / tot).height(6.dp).background(ZONE_COLORS[z], RoundedCornerShape(3.dp)))
                }
                Text(clock(t[z - 1]), fontSize = 10.sp, color = MUTED)
            }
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
        // in alto lo spazio per battito e durata curvi
        Box(Modifier.fillMaxSize().padding(top = 42.dp, bottom = 10.dp), contentAlignment = Alignment.Center) { page(p) }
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

/** Esercizio attivo: serie (✎ per cambiarle), obiettivo della serie, annulla / completa / prossimo esercizio. */
@Composable
private fun ActivePage(store: Store, s: JSONObject, c: Int, onChange: () -> Unit, onEdit: (Int) -> Unit) {
    val ctx = LocalContext.current
    if (c < 0) {
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.padding(horizontal = 24.dp)) {
            Text("💪", fontSize = 26.sp)
            Text("Esercizi finiti", fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
            Small("Indietro per terminare")
            if (Plan.exercises(s).length() > 0) RoundIcon("↶", 34, SURFACE_2) { if (Plan.undoLast(s)) onChange() }
        }
        return
    }
    val e = Plan.ex(s, c)
    val sets = e.setsList()
    val active = Plan.activeSet(e)
    var setStart by remember(c, active) { mutableLongStateOf(System.currentTimeMillis()) }
    val normal = sets.count { it.optString("set_type") != "warmup" }
    Column(Modifier.fillMaxWidth().padding(horizontal = 26.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(3.dp)) {
        if (Plan.grouped(e)) Plan.giro(s, c).let { (n, tot) -> Text("CIRCUITO · GIRO $n DI $tot", fontSize = 9.sp, color = ACCENT, letterSpacing = 1.sp) }
        Text(e.optString("name"), fontWeight = FontWeight.Bold, fontSize = 14.sp, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis, lineHeight = 16.sp)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            val label = when {
                active < 0 -> "Serie finite"
                sets[active].optString("set_type") == "warmup" -> "Riscaldamento"
                else -> "Serie ${sets.take(active + 1).count { it.optString("set_type") != "warmup" }} di $normal"
            }
            Text(label, fontSize = 13.sp, color = if (active < 0) DONE else MUTED)
            MiniButton("✎") { onEdit(c) }
        }
        if (active >= 0) ValuesPill(sets[active])
        Spacer(Modifier.height(2.dp))
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            RoundIcon("↶", 32, SURFACE_2) { if (Plan.undoLast(s)) onChange() }
            if (active >= 0) RoundIcon("✓", 52, ACCENT) {
                val end = System.currentTimeMillis()
                val st = sets[active]
                Plan.completeSet(s, c, active, Instant.ofEpochMilli(end), Instant.ofEpochMilli(setStart))
                WorkoutService.hrBetween(setStart, end)?.let { (avg, max) -> st.put("hr_avg", Math.round(avg * 10) / 10.0).put("hr_max", max) }
                if (store.vibrateOnSet) ctx.getSystemService(Vibrator::class.java)?.vibrate(VibrationEffect.createOneShot(60, VibrationEffect.DEFAULT_AMPLITUDE))
                setStart = end
                onChange()
            } else RoundIcon("»", 52, ACCENT) { Plan.completeExercise(s); onChange() }
            RoundIcon("»", 32, SURFACE_2, enabled = active >= 0) { Plan.completeExercise(s); onChange() }
        }
    }
}

/** Ripetizioni × kg della serie attiva (solo da leggere: si cambiano con ✎). */
@Composable
private fun ValuesPill(st: JSONObject) {
    val timed = Plan.timed(st)
    val v1 = Plan.value(st, if (timed) "duration_s" else "reps")?.let { Plan.fmt(it) } ?: "–"
    val v2 = Plan.value(st, "weight_kg")?.let { Plan.fmt(it) }
    Row(Modifier.background(SURFACE, RoundedCornerShape(16.dp)).padding(horizontal = 14.dp, vertical = 3.dp),
        verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(3.dp)) {
        Text(v1, fontSize = 22.sp, fontWeight = FontWeight.Bold)
        Text(if (timed) "s" else "rip", fontSize = 11.sp, color = MUTED, modifier = Modifier.padding(bottom = 4.dp))
        if (v2 != null) {
            Text(" × ", fontSize = 15.sp, color = MUTED, modifier = Modifier.padding(bottom = 2.dp))
            Text(v2, fontSize = 22.sp, fontWeight = FontWeight.Bold)
            Text("kg", fontSize = 11.sp, color = MUTED, modifier = Modifier.padding(bottom = 4.dp))
        }
    }
}

/** Esercizio successivo: numero di serie e ✎ (serie, poi ripetizioni e kg di ognuna). */
@Composable
private fun UpcomingPage(s: JSONObject, i: Int, onEdit: () -> Unit) {
    val e = Plan.ex(s, i)
    Column(Modifier.fillMaxWidth().padding(horizontal = 24.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text("DOPO", fontSize = 10.sp, color = MUTED, letterSpacing = 1.sp)
        Text(e.optString("name"), fontWeight = FontWeight.Bold, fontSize = 16.sp, textAlign = TextAlign.Center, maxLines = 2,
            overflow = TextOverflow.Ellipsis, modifier = Modifier.alpha(0.9f))
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("${e.setsList().size} serie", fontSize = 13.sp, color = MUTED)
            MiniButton("✎", onEdit)
        }
    }
}

/** Riepilogo: tutti gli esercizi, con l'attivo e i completati in evidenza. Tocco per il dettaglio. */
@Composable
private fun SummaryPage(s: JSONObject, c: Int, onOpen: (Int) -> Unit) {
    val n = Plan.exercises(s).length()
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(start = 18.dp, end = 18.dp, bottom = 24.dp),
        horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(5.dp)) {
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

/** Riga di una serie: numero (R = riscaldamento, ✓ = fatta), ripetizioni × kg, battito medio. */
@Composable
private fun SetRow(st: JSONObject, number: Int, onClick: (() -> Unit)? = null) {
    val warm = st.optString("set_type") == "warmup"
    val status = st.optString("status")
    Row(Modifier.fillMaxWidth().background(SURFACE, RoundedCornerShape(14.dp))
        .then(if (onClick != null) Modifier.clickable(onClick = onClick) else Modifier)
        .padding(horizontal = 10.dp, vertical = 7.dp).alpha(if (status == "skipped") 0.45f else 1f),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Box(Modifier.size(20.dp).background(if (status == "done") DONE else SURFACE_2, CircleShape), contentAlignment = Alignment.Center) {
            Text(if (status == "done") "✓" else if (warm) "R" else "$number", fontSize = 10.sp, fontWeight = FontWeight.Bold, color = Color.White)
        }
        Text(setText(st), fontSize = 14.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
        st.optIntOrNull("hr_avg")?.let { Text("$it bpm", fontSize = 10.sp, color = HEART) }
    }
}

/** Numeri delle serie: le serie di riscaldamento non contano. */
/** Serie fatta di un circuito nel riepilogo: esercizio e valori sulla stessa riga. */
@Composable
private fun CircuitRow(name: String, st: JSONObject) {
    Row(Modifier.fillMaxWidth().background(SURFACE, RoundedCornerShape(14.dp)).padding(horizontal = 10.dp, vertical = 7.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Box(Modifier.size(20.dp).background(DONE, CircleShape), contentAlignment = Alignment.Center) {
            Text("✓", fontSize = 10.sp, fontWeight = FontWeight.Bold, color = Color.White)
        }
        Text(name, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        Text(setText(st), fontSize = 13.sp, fontWeight = FontWeight.Bold)
    }
}

private fun setNumbers(sets: List<JSONObject>): List<Int> {
    var n = 0
    return sets.map { if (it.optString("set_type") != "warmup") ++n else 0 }
}

/** Dettaglio di un esercizio: serie, ripetizioni, peso, battito. */
@Composable
private fun Detail(e: JSONObject, back: () -> Unit) {
    val sets = e.setsList()
    val numbers = setNumbers(sets)
    WatchList {
        item { Text(e.optString("name"), fontWeight = FontWeight.Bold, fontSize = 15.sp, textAlign = TextAlign.Center) }
        sets.forEachIndexed { j, st -> item { SetRow(st, numbers[j]) } }
        item { Text("Indietro", fontSize = 12.sp, color = ACCENT, modifier = Modifier.clickable(onClick = back).padding(8.dp)) }
    }
}

/**
 * Modifica di un esercizio: rotella del numero di serie → elenco delle serie → tocco su una serie → rotelle di
 * ripetizioni (o secondi) e kg di quella serie. Indietro torna al passo precedente.
 */
@Composable
private fun ExerciseEditor(e: JSONObject, onChange: () -> Unit, onClose: () -> Unit) {
    var step by remember { mutableIntStateOf(-2) }                     // -2 serie · -1 elenco · j valori della serie j
    var tick by remember { mutableIntStateOf(0) }
    BackHandler { if (step >= 0) step = -1 else onClose() }
    val sets = e.setsList()
    when {
        step == -2 -> SetsWheel(e) { count -> Plan.setCount(e, count); onChange(); tick++; step = -1 }
        step == -1 -> {
            val numbers = setNumbers(sets)
            WatchList {
                item { Text(e.optString("name"), fontWeight = FontWeight.Bold, fontSize = 14.sp, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis) }
                item { Small("Tocca una serie per ripetizioni e kg") }
                sets.forEachIndexed { j, st -> item(key = "$j-$tick") { SetRow(st, numbers[j]) { step = j } } }
                item { RoundIcon("✓", 40, ACCENT, onClick = onClose) }
            }
        }
        else -> sets.getOrNull(step)?.let { st ->
            val label = if (st.optString("set_type") == "warmup") "Riscaldamento" else "Serie ${setNumbers(sets)[step]}"
            ValuesWheel(st, label) { v1, kg ->
                Plan.setValue(st, if (Plan.timed(st)) "duration_s" else "reps", v1)
                Plan.setValue(st, "weight_kg", kg)
                onChange(); tick++; step = -1
            }
        } ?: run { step = -1 }
    }
}

/** Rotella per il numero di serie. */
@Composable
private fun SetsWheel(e: JSONObject, done: (Int) -> Unit) {
    val count = e.setsList().size.coerceAtLeast(1)
    val state = rememberPickerState(initialNumberOfOptions = 20, initiallySelectedOption = (count - 1).coerceIn(0, 19))
    Column(Modifier.fillMaxSize().background(Color.Black).padding(top = 28.dp, bottom = 16.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.SpaceBetween) {
        Text("Serie", fontSize = 13.sp, color = MUTED)
        Picker(state = state, contentDescription = "Numero di serie", modifier = Modifier.size(width = 90.dp, height = 104.dp)) { i ->
            Text("${i + 1}", fontSize = 30.sp, fontWeight = FontWeight.Bold, color = if (i == state.selectedOption) Color.White else MUTED)
        }
        RoundIcon("✓", 46, ACCENT) { done(state.selectedOption + 1) }
    }
}

/** Rotelle per ripetizioni (o secondi) e kg di una serie. */
@Composable
private fun ValuesWheel(st: JSONObject, title: String, done: (Double, Double?) -> Unit) {
    val timed = Plan.timed(st)
    val step1 = if (timed) 5 else 1
    val max1 = if (timed) 120 else 100                                // 0..600 s o 0..100 ripetizioni
    val v1 = ((Plan.value(st, if (timed) "duration_s" else "reps") ?: if (timed) 30.0 else 10.0) / step1).toInt().coerceIn(0, max1)
    val kgOptions = 501                                                // 0..250 kg a passi di 0,5
    val v2 = ((Plan.value(st, "weight_kg") ?: 0.0) * 2).toInt().coerceIn(0, kgOptions - 1)
    val p1 = rememberPickerState(initialNumberOfOptions = max1 + 1, initiallySelectedOption = v1)
    val p2 = rememberPickerState(initialNumberOfOptions = kgOptions, initiallySelectedOption = v2)
    Column(Modifier.fillMaxSize().background(Color.Black).padding(top = 26.dp, bottom = 14.dp), horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.SpaceBetween) {
        Text(title, fontSize = 12.sp, color = MUTED)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Picker(state = p1, contentDescription = if (timed) "Secondi" else "Ripetizioni", modifier = Modifier.size(width = 70.dp, height = 96.dp)) { i ->
                    Text("${i * step1}", fontSize = 26.sp, fontWeight = FontWeight.Bold, color = if (i == p1.selectedOption) Color.White else MUTED)
                }
                Text(if (timed) "sec" else "rip", fontSize = 10.sp, color = MUTED)
            }
            Text("×", fontSize = 18.sp, color = MUTED)
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Picker(state = p2, contentDescription = "Chili", modifier = Modifier.size(width = 90.dp, height = 96.dp)) { i ->
                    Text(Plan.fmt(i / 2.0), fontSize = 26.sp, fontWeight = FontWeight.Bold, color = if (i == p2.selectedOption) Color.White else MUTED)
                }
                Text("kg", fontSize = 10.sp, color = MUTED)
            }
        }
        RoundIcon("✓", 46, ACCENT) { done((p1.selectedOption * step1).toDouble(), (p2.selectedOption / 2.0).takeIf { it > 0 }) }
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

// ---------- riepilogo finale ----------

/** Dopo «Termina»: tempo, battito (medio, massimo, andamento) ed esercizi fatti con le serie. */
@Composable
private fun FinishSummary(store: Store, s: JSONObject, close: () -> Unit) {
    val hr = remember(s) { store.hr(s.optString("id")) }
    val endMs = runCatching { Instant.parse(s.getString("ended_at")).toEpochMilli() }.getOrDefault(System.currentTimeMillis())
    SummaryView("Allenamento finito", s, hr, Plan.elapsedMs(s, endMs) / 1000, remember(s) { store.calories(s.optString("id")) }, store.hrMax, close)
}

/** Un allenamento dello storico: lo stesso riepilogo di fine allenamento, con i dati arrivati dal server. */
@Composable
private fun HistoryDetail(store: Store, h: JSONObject, close: () -> Unit) {
    val hr = remember(h) {
        val a = h.optJSONArray("hr") ?: org.json.JSONArray()
        (0 until a.length()).mapNotNull { i -> a.optJSONArray(i)?.let { it.optLong(0) to it.optInt(1) } }
    }
    val kcal = if (h.isNull("calories")) null else h.optDouble("calories").takeIf { !it.isNaN() }
    SummaryView(historyDate(h), h, hr, h.optLong("duration_s"), kcal, store.hrMax, close)
}

/** Storico: gli ultimi allenamenti completati (anche quelli fatti dalla dashboard), dal più recente. */
@Composable
private fun History(store: Store, version: Int, open: (String) -> Unit) {
    val ctx = LocalContext.current
    val items = remember(version) { store.history() }
    var asked by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) {
        launch(Dispatchers.IO) { WearLink.send(ctx, WearLink.HISTORY_GET, "{}") }
        delay(6000)
        asked = true
    }
    WatchList {
        item { Text("Storico", fontWeight = FontWeight.Bold, fontSize = 15.sp) }
        items.forEach { h ->
            val exercises = h.optJSONArray("exercises")?.length() ?: 0
            item(key = h.optString("id")) {
                ProgramCard(h.optString("name"), "${historyDate(h)} · ${clock(h.optLong("duration_s"))}",
                    "${exercisesLabel(exercises)} · ${h.optInt("sets_done")} serie", highlight = false) { open(h.optString("id")) }
            }
        }
        if (items.isEmpty()) item {
            Small(if (asked) "Nessun allenamento: il telefono non risponde o non ne hai ancora completati" else "Caricamento dal telefono…")
        }
    }
}

/** "sab 28 nov · 18:05" nell'ora dell'orologio. */
private fun historyDate(h: JSONObject): String = runCatching {
    Instant.parse(h.getString("started_at")).atZone(java.time.ZoneId.systemDefault())
        .format(java.time.format.DateTimeFormatter.ofPattern("EEE d MMM · HH:mm", java.util.Locale.ITALIAN))
}.getOrDefault("")

/** Riepilogo di un allenamento: durata, battito, calorie, grafico e zone, serie fatte per esercizio. */
@Composable
private fun SummaryView(title: String, s: JSONObject, hr: List<Pair<Long, Int>>, elapsed: Long, kcal: Double?, hrMax: Int, close: () -> Unit) {
    BackHandler(onBack = close)
    val exercises = (0 until Plan.exercises(s).length()).map { Plan.ex(s, it) }.filter { e -> e.setsList().any { it.optString("status") == "done" } }
    val doneSets = exercises.sumOf { e -> e.setsList().count { it.optString("status") == "done" } }
    val avg = hr.takeIf { it.isNotEmpty() }?.map { it.second }?.average()?.toInt()
    val max = hr.maxOfOrNull { it.second }
    WatchList {
        item { Text(title, fontSize = 12.sp, color = MUTED) }
        item { Text(s.optString("name"), fontWeight = FontWeight.Bold, fontSize = 15.sp, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis) }
        item { Text(clock(elapsed), fontSize = 34.sp, fontWeight = FontWeight.Bold, color = ACCENT) }
        item { Small("${exercisesLabel(exercises.size)} · $doneSets serie") }
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                Stat(avg?.toString() ?: "--", "FC media")
                Stat(max?.toString() ?: "--", "FC max")
                if (kcal != null) Stat(kcal.roundToInt().toString(), "kcal", ACCENT)
            }
        }
        if (hr.size >= 2) item { HrChart(hr) }
        if (hr.size >= 2) item { ZoneTimes(hr, hrMax) }
        // blocchi nell'ordine dell'allenamento: i circuiti divisi per giro, gli altri esercizio per esercizio
        exercises.groupBy { it.optInt("block_index") }.values.forEach { block ->
            if (Plan.grouped(block.first())) {
                val giri = sortedMapOf<Int, MutableList<Pair<String, JSONObject>>>()
                block.forEach { e ->
                    e.setsList().forEachIndexed { j, st ->
                        if (st.optString("status") == "done") giri.getOrPut(st.optInt("n", j)) { mutableListOf() } += e.optString("name") to st
                    }
                }
                item { Text("CIRCUITO · ${giri.size} ${if (giri.size == 1) "GIRO" else "GIRI"}", fontSize = 10.sp, color = ACCENT, letterSpacing = 1.sp, modifier = Modifier.padding(top = 8.dp)) }
                giri.entries.forEachIndexed { k, (_, rows) ->
                    item { Text("Giro ${k + 1}", fontSize = 11.sp, color = MUTED, modifier = Modifier.padding(top = 2.dp)) }
                    rows.forEach { (name, st) -> item { CircuitRow(name, st) } }
                }
            } else block.forEach { e ->
                val sets = e.setsList()
                val numbers = setNumbers(sets)
                item { Text(e.optString("name"), fontSize = 13.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 6.dp)) }
                sets.forEachIndexed { j, st -> if (st.optString("status") == "done") item { SetRow(st, numbers[j]) } }
            }
        }
        item { Box(Modifier.padding(top = 8.dp)) { RoundIcon("✓", 46, ACCENT, onClick = close) } }
    }
}

@Composable
private fun Stat(value: String, label: String, color: Color = HEART) {
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Text(value, fontSize = 20.sp, fontWeight = FontWeight.Bold, color = color)
        Text(label, fontSize = 10.sp, color = MUTED)
    }
}

/** Andamento del battito durante l'allenamento. */
@Composable
private fun HrChart(points: List<Pair<Long, Int>>) {
    val t0 = points.first().first
    val span = (points.last().first - t0).coerceAtLeast(1).toFloat()
    val lo = points.minOf { it.second } - 5
    val hi = points.maxOf { it.second } + 5
    Column(Modifier.fillMaxWidth().background(SURFACE, RoundedCornerShape(14.dp)).padding(10.dp)) {
        Row(Modifier.fillMaxWidth()) {
            Text("Battito", fontSize = 10.sp, color = MUTED, modifier = Modifier.weight(1f))
            Text("$lo–$hi bpm", fontSize = 10.sp, color = MUTED)
        }
        Canvas(Modifier.fillMaxWidth().height(56.dp).padding(top = 4.dp)) {
            val path = Path()
            points.forEachIndexed { i, (t, v) ->
                val x = (t - t0) / span * size.width
                val y = size.height - (v - lo).toFloat() / (hi - lo) * size.height
                if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
            }
            drawLine(SURFACE_2, Offset(0f, size.height), Offset(size.width, size.height), strokeWidth = 1f)
            drawPath(path, HEART, style = Stroke(width = 2.dp.toPx()))
        }
    }
}

// ---------- componenti ----------

@Composable
private fun RoundIcon(text: String, sizeDp: Int, color: Color, enabled: Boolean = true, onClick: () -> Unit) {
    Box(Modifier.requiredSize(sizeDp.dp).alpha(if (enabled) 1f else 0.35f).background(color, CircleShape)
        .clickable(enabled = enabled, onClick = onClick), contentAlignment = Alignment.Center) {
        Text(text, fontSize = (sizeDp * 0.42f).sp, fontWeight = FontWeight.Bold, color = Color.White)
    }
}

@Composable
private fun IconCircle(icon: ImageVector, description: String, sizeDp: Int, color: Color, onClick: () -> Unit) {
    Box(Modifier.size(sizeDp.dp).background(color, CircleShape).clickable(onClick = onClick), contentAlignment = Alignment.Center) {
        Icon(icon, contentDescription = description, tint = Color.White, modifier = Modifier.size((sizeDp * 0.5f).dp))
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

private fun exercisesLabel(n: Int) = if (n == 1) "1 esercizio" else "$n esercizi"

private fun clock(seconds: Long): String {
    val s = seconds.coerceAtLeast(0)
    return if (s >= 3600) "%d:%02d:%02d".format(s / 3600, s % 3600 / 60, s % 60) else "%d:%02d".format(s / 60, s % 60)
}
