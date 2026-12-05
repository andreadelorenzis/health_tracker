// Activity types and definitions shared by Activities, Runs and detail.
export const TYPES = {
  running: { label: "Corsa", color: "var(--a-runs)" }, treadmill: { label: "Tapis roulant", color: "var(--a-runs)" },
  walking: { label: "Camminata", color: "var(--a-act)" }, hiking: { label: "Escursione", color: "var(--a-act)" },
  cycling: { label: "Ciclismo", color: "var(--m-carbs)" }, swimming: { label: "Nuoto", color: "var(--s-light)" },
  strength: { label: "Allenamento di forza", color: "var(--a-gym)" }, workout: { label: "Palestra", color: "var(--a-gym)" },
  yoga: { label: "Yoga", color: "var(--a-sleep)" }, elliptical: { label: "Ellittica", color: "var(--m-fiber)" }, other: { label: "Altro allenamento", color: "var(--muted)" },
};
export const actType = (t) => TYPES[t] || { label: t, color: "var(--muted)" };
export const isRun = (t) => t === "running" || t === "treadmill";
export const DIST_LABEL = { 1000: "1 km", 5000: "5 km", 10000: "10 km", 21097: "Mezza", 42195: "Maratona" };
export const ZONES = [
  { name: "Z1", label: "Recupero", from: 0.5, to: 0.6, color: "var(--z1)" }, { name: "Z2", label: "Aerobica", from: 0.6, to: 0.7, color: "var(--z2)" },
  { name: "Z3", label: "Tempo", from: 0.7, to: 0.8, color: "var(--z3)" }, { name: "Z4", label: "Soglia", from: 0.8, to: 0.9, color: "var(--z4)" },
  { name: "Z5", label: "Massimale", from: 0.9, to: 1.01, color: "var(--z5)" },
];
// rest > 0: Karvonen zones (fractions of the heart rate reserve)
export function zoneTimes(hr, hrMax, rest = 0) {
  const t = ZONES.map(() => 0);
  for (let i = 1; i < hr.length; i++) {
    const dt = Math.min(hr[i][0] - hr[i - 1][0], 30), f = (hr[i][1] - rest) / (hrMax - rest);
    let z = ZONES.findIndex((zz) => f >= zz.from && f < zz.to);
    if (z < 0) z = f >= 1 ? 4 : 0;
    t[z] += dt;
  }
  return t;
}
// running technique: watch score 0-2, score_ratio = % of time in each score
export const SCORE = [{ label: "da migliorare", color: "var(--z5)" }, { label: "nella media", color: "var(--z3)" }, { label: "ottimo", color: "var(--z2)" }];
export const DYNAMICS = {
  stiffness: { label: "Rigidità", unit: "kN/m", value: (v) => v / 1000, fmt: (v) => v.toFixed(1), hint: "Quanto la gamba lavora da molla: più alta, più energia restituita a ogni passo." },
  effective_contact_time: { label: "Tempo di contatto", unit: "ms", value: (v) => v, fmt: (v) => String(Math.round(v)), hint: "Quanto resta il piede a terra a ogni passo." },
  effective_flight_time: { label: "Tempo di volo", unit: "ms", value: (v) => v, fmt: (v) => String(Math.round(v)), hint: "Quanto si resta in aria tra un appoggio e l'altro." },
  undulation: { label: "Oscillazione verticale", unit: "cm", value: (v) => v * 100, fmt: (v) => v.toFixed(1), hint: "Quanto sale e scende il corpo a ogni passo." },
  regularity: { label: "Regolarità", unit: "%", value: (v) => v * 100, fmt: (v) => v.toFixed(1), hint: "Quanto sono uguali tra loro i passi." },
  asymmetry: { label: "Asimmetria", unit: "%", value: (v) => Math.abs(v) * 100, fmt: (v) => v.toFixed(1), hint: "Differenza tra gamba sinistra e destra." },
};
export const RANK = { 1: "record", 2: "2° tempo", 3: "3° tempo" };
