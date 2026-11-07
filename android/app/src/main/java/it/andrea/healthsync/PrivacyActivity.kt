package it.andrea.healthsync

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

/** Informativa mostrata da Health Connect quando l'utente chiede perché servono i permessi. */
class PrivacyActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            AppTheme {
                Surface(Modifier.fillMaxSize()) {
                    Column(Modifier.padding(24.dp)) {
                        Text("Uso dei dati", style = MaterialTheme.typography.headlineSmall)
                        Text(
                            "HealthSync legge da Health Connect le tue corse (sessioni, frequenza cardiaca, " +
                                "velocità, distanza, passi, calorie, dislivello e percorso GPS) e le invia " +
                                "SOLO al server che configuri tu nella tua rete locale. Nessun dato viene " +
                                "mandato a terzi.",
                            Modifier.padding(top = 16.dp),
                        )
                    }
                }
            }
        }
    }
}
