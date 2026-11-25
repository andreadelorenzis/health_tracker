package io.github.andreadelorenzis.healthsync

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.work.WorkInfo
import com.samsung.android.sdk.health.data.HealthDataService
import com.samsung.android.sdk.health.data.error.ErrorCode
import com.samsung.android.sdk.health.data.error.HealthDataException
import com.samsung.android.sdk.health.data.error.ResolvablePlatformException
import com.samsung.android.sdk.health.data.permission.Permission
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.DateFormat
import java.util.Date

private const val SAMSUNG_HEALTH_PACKAGE = "com.sec.android.app.shealth"

@Composable
fun AppTheme(content: @Composable () -> Unit) {
    val accent = Color(0xFFE8590C)
    MaterialTheme(
        colorScheme = if (isSystemInDarkTheme()) darkColorScheme(primary = Color(0xFFFF7A33))
        else lightColorScheme(primary = accent),
        content = content,
    )
}

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        SyncWorker.schedulePeriodic(this)
        WifiWatch.arm(this)
        setContent { AppTheme { Surface(Modifier.fillMaxSize()) { MainScreen() } } }
    }
}

/** Messaggio comprensibile per gli errori più comuni del Samsung Health Data SDK. */
private fun describe(e: HealthDataException): String = when (e.errorCode) {
    ErrorCode.ERR_PLATFORM_NOT_INSTALLED -> "Samsung Health non è installato."
    ErrorCode.ERR_OLD_VERSION_PLATFORM -> "Samsung Health va aggiornato (serve la 6.30.2 o successiva)."
    ErrorCode.ERR_PLATFORM_DISABLED -> "Samsung Health è disattivato."
    ErrorCode.ERR_PLATFORM_NOT_INITIALIZED -> "Apri Samsung Health almeno una volta e completa la configurazione."
    ErrorCode.ERR_INVALID_CALLER, ErrorCode.ERR_ACCESS_CONTROL ->
        "Samsung Health rifiuta l'accesso: attiva la modalità sviluppatore (lettura dati) in " +
            "Samsung Health → Impostazioni → Informazioni su Samsung Health."
    else -> "Errore Samsung Health (${e.errorCode}): ${e.errorMessage}"
}

@Composable
fun MainScreen() {
    val context = LocalContext.current
    val activity = context as Activity
    val prefs = remember { Prefs(context) }
    val scope = rememberCoroutineScope()
    val store = remember { HealthDataService.getStore(context.applicationContext) }

    var url by remember { mutableStateOf(prefs.serverUrl) }
    var token by remember { mutableStateOf(prefs.token) }
    var testResult by remember { mutableStateOf("") }
    var granted by remember { mutableStateOf<Set<Permission>>(emptySet()) }
    var shError by remember { mutableStateOf("") }
    var status by remember { mutableStateOf(prefs.status) }
    var statusAt by remember { mutableStateOf(prefs.statusAt) }
    var history by remember { mutableStateOf(prefs.history) }

    fun refreshPermissions() {
        scope.launch {
            try {
                granted = store.getGrantedPermissions(ALL_PERMISSIONS)
                shError = ""
            } catch (e: HealthDataException) {
                shError = describe(e)
            }
        }
    }

    fun requestPermissions() {
        scope.launch {
            try {
                store.requestPermissions(ALL_PERMISSIONS, activity)
            } catch (e: ResolvablePlatformException) {
                // es. Samsung Health da aggiornare o condizioni da accettare: Samsung mostra la sua schermata
                if (e.hasResolution) e.resolve(activity) else shError = describe(e)
            } catch (e: HealthDataException) {
                shError = describe(e)
            }
            refreshPermissions()
        }
    }

    // rilegge i permessi ogni volta che torni nell'app (es. dopo averli cambiati in Samsung Health)
    LifecycleResumeEffect(store) {
        refreshPermissions()
        history = prefs.history
        onPauseOrDispose { }
    }

    // aggiorna lo stato quando il job "sincronizza ora" cambia
    val workInfos by SyncWorker.nowWorkFlow(context).collectAsState(initial = emptyList())
    // RUNNING = sta sincronizzando; ENQUEUED/BLOCKED = in attesa (di rete o del nuovo tentativo dopo un errore)
    val pending = workInfos.firstOrNull { !it.state.isFinished }
    val running = pending?.state == WorkInfo.State.RUNNING
    val waiting = pending != null && !running
    LaunchedEffect(workInfos) {
        status = prefs.status
        statusAt = prefs.statusAt
        history = prefs.history
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text("HealthSync", style = MaterialTheme.typography.headlineMedium)
        Text(
            "Invia le attività (corse, camminate, allenamenti) da Samsung Health al tuo Health Tracker in LAN.",
            style = MaterialTheme.typography.bodyMedium,
        )

        // --- Samsung Health ---
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("1. Samsung Health", style = MaterialTheme.typography.titleMedium)
                PermLine("Allenamenti", PERM_EXERCISE in granted)
                PermLine("Percorsi GPS", PERM_ROUTE in granted)
                HEALTH_PERMISSIONS.forEach { (label, perm) -> PermLine(label, perm in granted) }
                if (shError.isNotEmpty()) Text(shError, color = MaterialTheme.colorScheme.error)
                Text(
                    "Serve la modalità sviluppatore di Samsung Health (lettura dati): " +
                        "Samsung Health → Impostazioni → Informazioni su Samsung Health.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = { requestPermissions() }) { Text("Concedi permessi") }
                    OutlinedButton(onClick = { openSamsungHealth(context) }) { Text("Apri Samsung Health") }
                }
            }
        }

        // --- Server ---
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("2. Server", style = MaterialTheme.typography.titleMedium)
                OutlinedTextField(
                    value = url, onValueChange = { url = it }, singleLine = true,
                    label = { Text("URL (es. http://192.168.1.50:8090)") }, modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = token, onValueChange = { token = it }, singleLine = true,
                    label = { Text("Token (INGEST_TOKEN del file .env)") },
                    visualTransformation = PasswordVisualTransformation(), modifier = Modifier.fillMaxWidth(),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = {
                        prefs.serverUrl = url; prefs.token = token
                        url = prefs.serverUrl
                        testResult = "Salvato"
                    }) { Text("Salva") }
                    OutlinedButton(onClick = {
                        prefs.serverUrl = url; prefs.token = token
                        testResult = "Provo…"
                        scope.launch {
                            testResult = try {
                                val last = withContext(Dispatchers.IO) { ApiClient(prefs.serverUrl, prefs.token).lastSync() }
                                "Connesso ✓  ultima attività ricevuta: ${last ?: "nessuna"}"
                            } catch (e: Exception) {
                                "Errore: ${e.message}"
                            }
                        }
                    }) { Text("Prova connessione") }
                }
                if (testResult.isNotEmpty()) Text(testResult, style = MaterialTheme.typography.bodySmall)
            }
        }

        // --- Sync ---
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("3. Sincronizzazione", style = MaterialTheme.typography.titleMedium)
                Text("Automatica appena torni su un Wi-Fi e ogni 30 minuti mentre ci sei.", style = MaterialTheme.typography.bodySmall)
                Button(enabled = !running, onClick = { SyncWorker.syncNow(context) }) {
                    Text(when {
                        running -> "Sincronizzazione in corso…"
                        waiting -> "Riprova ora"
                        else -> "Sincronizza ora"
                    })
                }
                Text(status)
                if (waiting) Text("Nuovo tentativo automatico tra qualche minuto.", style = MaterialTheme.typography.bodySmall)
                if (statusAt > 0) Text(
                    DateFormat.getDateTimeInstance().format(Date(statusAt)),
                    style = MaterialTheme.typography.bodySmall,
                )
                if (history.isNotEmpty()) {
                    Text("Ultime sincronizzazioni", style = MaterialTheme.typography.labelLarge, modifier = Modifier.padding(top = 8.dp))
                    val fmt = DateFormat.getDateTimeInstance(DateFormat.SHORT, DateFormat.SHORT)
                    history.forEach { h ->
                        Text(
                            "${fmt.format(Date(h.at))} · ${h.trigger} · " + if (h.ok) "✓" else "✗ ${h.msg}",
                            style = MaterialTheme.typography.bodySmall,
                            color = if (h.ok) Color.Unspecified else MaterialTheme.colorScheme.error,
                        )
                    }
                }
            }
        }

        // --- Orologio ---
        var gymPending by remember { mutableStateOf(GymRelay.pendingCount(context)) }
        var gymResult by remember { mutableStateOf("") }
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("4. Palestra sull'orologio", style = MaterialTheme.typography.titleMedium)
                Text(
                    "L'app Palestra del Galaxy Watch riceve i programmi da qui e manda gli allenamenti al server tramite " +
                        "questo telefono, anche più tardi se il server non è raggiungibile.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Text(if (gymPending == 0) "Nessun allenamento in attesa" else "Allenamenti in attesa del server: $gymPending")
                OutlinedButton(onClick = {
                    gymResult = "Invio…"
                    scope.launch {
                        val ok = withContext(Dispatchers.IO) { GymRelay.flush(context) }
                        gymPending = GymRelay.pendingCount(context)
                        gymResult = if (ok) "Fatto" else "Server non raggiungibile: riprovo da solo quando c'è rete"
                    }
                }) { Text("Invia ora") }
                if (gymResult.isNotEmpty()) Text(gymResult, style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

private fun openSamsungHealth(context: Context) {
    val intent = context.packageManager.getLaunchIntentForPackage(SAMSUNG_HEALTH_PACKAGE)
        ?: Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=$SAMSUNG_HEALTH_PACKAGE"))
    try {
        context.startActivity(intent)
    } catch (e: Exception) {
        Toast.makeText(context, "Samsung Health non trovato", Toast.LENGTH_SHORT).show()
    }
}

@Composable
private fun PermLine(label: String, ok: Boolean) {
    Text("${if (ok) "✓" else "✗"}  $label", color = if (ok) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
}
