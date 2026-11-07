package it.andrea.healthsync

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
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
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.text.DateFormat
import java.util.Date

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
        setContent { AppTheme { Surface(Modifier.fillMaxSize()) { MainScreen() } } }
    }
}

@Composable
fun MainScreen() {
    val context = LocalContext.current
    val prefs = remember { Prefs(context) }
    val scope = rememberCoroutineScope()

    var url by remember { mutableStateOf(prefs.serverUrl) }
    var token by remember { mutableStateOf(prefs.token) }
    var testResult by remember { mutableStateOf("") }
    var granted by remember { mutableStateOf<Set<String>>(emptySet()) }
    var status by remember { mutableStateOf(prefs.status) }
    var statusAt by remember { mutableStateOf(prefs.statusAt) }

    val sdkStatus = remember { HealthConnectClient.getSdkStatus(context) }
    val hcAvailable = sdkStatus == HealthConnectClient.SDK_AVAILABLE
    val client = remember { if (hcAvailable) HealthConnectClient.getOrCreate(context) else null }

    val permLauncher = rememberLauncherForActivityResult(
        PermissionController.createRequestPermissionResultContract()
    ) { granted = it }

    LaunchedEffect(client) {
        client?.let { granted = it.permissionController.getGrantedPermissions() }
    }

    // aggiorna lo stato quando il job "sincronizza ora" cambia
    val workInfos by SyncWorker.nowWorkFlow(context).collectAsState(initial = emptyList())
    val running = workInfos.any { !it.state.isFinished }
    LaunchedEffect(workInfos) {
        status = prefs.status
        statusAt = prefs.statusAt
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text("HealthSync", style = MaterialTheme.typography.headlineMedium)
        Text(
            "Invia le corse da Health Connect al tuo Health Tracker in LAN.",
            style = MaterialTheme.typography.bodyMedium,
        )

        // --- Health Connect ---
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("1. Health Connect", style = MaterialTheme.typography.titleMedium)
                if (!hcAvailable) {
                    Text("Health Connect non è disponibile o va aggiornato.")
                    Button(onClick = {
                        context.startActivity(Intent(Intent.ACTION_VIEW,
                            Uri.parse("market://details?id=com.google.android.apps.healthdata")))
                    }) { Text("Installa / aggiorna") }
                } else {
                    val base = HC_PERMISSIONS.filterNot { it.contains("BACKGROUND") || it.contains("HISTORY") || it.contains("ROUTES") }
                    Text("Permessi base: ${base.count { it in granted }}/${base.size}")
                    PermLine("Percorsi GPS", "android.permission.health.READ_EXERCISE_ROUTES" in granted)
                    PermLine("Lettura in background", "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND" in granted)
                    PermLine("Storico (oltre 30 giorni)", "android.permission.health.READ_HEALTH_DATA_HISTORY" in granted)
                    Button(onClick = { permLauncher.launch(HC_PERMISSIONS) }) { Text("Concedi permessi") }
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
                                "Connesso ✓  ultima corsa ricevuta: ${last ?: "nessuna"}"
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
                Text("Automatica ogni ora quando sei su Wi-Fi.", style = MaterialTheme.typography.bodySmall)
                Button(enabled = !running, onClick = { SyncWorker.syncNow(context) }) {
                    Text(if (running) "Sincronizzazione in corso…" else "Sincronizza ora")
                }
                Text(status)
                if (statusAt > 0) Text(
                    DateFormat.getDateTimeInstance().format(Date(statusAt)),
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }
    }
}

@Composable
private fun PermLine(label: String, ok: Boolean) {
    Text("${if (ok) "✓" else "✗"}  $label", color = if (ok) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.error)
}
