# Robustez_closed_loop_SFTP: lazo cerrado SF/TP a 670, 850 y 950 km

Los 7 `.ini` del lazo cerrado SF/TP de `Test_SF_TP/1000_devices/` regenerados para tres escenarios, con la misma
metodología que `Test_KD/Robustez_closed_loop`: solo cambian las líneas del escenario y todo lo demás queda igual.

| Escenario | Altitud | meanAnomaly | epochDay = baseDay | Papel |
|---|---:|---:|---:|---|
| EU_670 | 670 | 105 | 1,5 | control: la órbita del lazo cerrado actual |
| EU_850 | 850 | 106 | 1,5 | borde del rango de entrenamiento (600–850 km) |
| EU_950 | 950 | 106 | 1,5 | fuera del rango de entrenamiento |

Los dispositivos son los de Europa (set ML, `devices/WorldWide-1000-ML.ini`), con N = 1000 y RAAN 85–125, 10 semillas y Ntx 1–8.

| `.ini` | Método | Corridas |
|---|---|---:|
| `Test_MLP_Policy_SFTP_alpha.ini` | MLP de política con memoria, α = 0,98, **sin raan** | 400 |
| `Test_SF_603010_TP12_SFTP.ini` | 60/30/10, TP 12 | 400 |
| `Test_SF_603010_TP13_SFTP.ini` | 60/30/10, TP 13 | 400 |
| `Test_SF_603010_TP14_SFTP.ini` | 60/30/10, TP 14 | 400 |
| `Test_SF_603010_TP14_SFTP_FV.ini` | 60/30/10 TP 14, primera oportunidad visible | 400 |
| `Test_SF_603010_TP14_SFTP_RV.ini` | 60/30/10 TP 14, oportunidad visible al azar | 400 |
| `Test_SF_603010_TP14_SFTP_Coin.ini` | 60/30/10 TP 14 con moneda (p = 0,05, 0,1, 0,2, 0,3, 0,5) | 2000 |

Son 4.400 corridas por escenario, **13.200 en total**.

## Correcciones respecto a las plantillas de 1000_devices

1. **Los CSV de los baselines se sobrescribían.** El nombre del CSV solo lleva `split_alt_raan_seed`, y el
   `outputDir` no incluía Ntx (ni `coin_odds` en Coin), así que los Ntx 1–8 escribían el mismo archivo. Ahora:
   `csv/<método>/Ntx_${myntx}/` (Coin: `coin_${coin_odds}/Ntx_${myntx}`; FV y RV: `budget_${mybudget}/Ntx_${myntx}`).
   **Esto también afecta a las corridas actuales de 670 en `Test_SF_TP/Closed_Loop/N_1000/TP1x_603010*`.**
2. **Coin:** `numTerminals = 1000` (la plantilla tenía 10, de prueba).
3. **mixFile:** los 6 baselines leen `Robustez_closed_loop_SFTP/mixes/mixes_603010_tp_robust.csv`, que tiene
   filas para alt 670, 850 y 950. `loadMix` busca por altitud, y el mixes actual solo tiene 670.
4. **MLP:** modelo y scaler de α = 0,98 en lugar de κ = 50.
5. **Menos disco, sin perder nada de lo que usan los gráficos y los GIFs:**
   - `**.param-recording = false`: el `.sca` pasa de ~14 MB a ~0,9 MB (el 94 % eran parámetros); los escalares se siguen grabando.
   - `**.vector-recording = false`: ningún script lee los `.vec`. Los GIFs salen solo del CSV; los gráficos, del CSV más
     escalares del `.sca`. OMNeT++ igual crea un `.vec` vacío (solo cabecera, ~0,7 MB con su `.vci`), y el lanzador lo
     borra después de cada `.ini`, **solo si no tiene ninguna línea de datos**.
   - Los CSV de transmisiones no cambian (los genera el simulador).

## Estructura

```
Robustez_closed_loop_SFTP/
  EU_670/N_1000/*.ini   EU_850/N_1000/*.ini   EU_950/N_1000/*.ini
  mixes/mixes_603010_tp_robust.csv      450 filas: 3 TP x 3 altitudes x 5 raan x 10 seeds
  run_scripts/run_EU_850.sh, run_EU_950.sh, run_EU_670.sh, run_all.sh
  tools/templates_N1000/                copia de los 7 .ini originales
  tools/make_mixes.py  make_inis.py  make_run_scripts.py  verify_inis.py
```

Salidas, con la carpeta ya copiada en `Test_SF_TP/`:
- CSV: `Test_SF_TP/Robustez_closed_loop_SFTP/<escenario>/N_1000/csv/...` (relativos a la carpeta de trabajo)
- `.sca`/`.vec`: `<escenario>/N_1000/results/<método>/...` (relativos al `.ini`)

## Pasos

1. Copiar la carpeta a `FLoRaSat_MLBox/simulations/Test_SF_TP/Robustez_closed_loop_SFTP/`.
2. Migrar el modelo nuevo: desde `9_My_MLP_policy_nprev_alpha/resultados/N_1000/alpha_0.98/best_seed/`
   (tras `python export_best_policy.py --N 1000`), copiar a `Test_SF_TP/mlmodels/N_1000/`:
   - `mlp_policy_N1000_alpha0.98_scripted.pt`, con el mismo nombre;
   - `scaler.json`, renombrado a `scaler_nprev_alpha0.98.json`.
3. **Adaptar el C++ del MLP de política a 7 entradas.** Hoy
   `Transmission_Predictor_MLP_Policy_SFTP.cc` exige `expectedInputs` con raan y `NUM_INPUTS = 8`
   (`.h`, línea 27), y `Ter_Dlk_KiWan.cc` (~línea 791) arma el vector con `sftp_in.raan`. Con el scaler nuevo la
   simulación del MLP se detendría con "scaler: inputs are not in the correct order". Los 6 baselines no dependen de esto.
4. Comprobar: `python3 tools/verify_inis.py` debe imprimir `FALLOS: 0` y ningún aviso.
5. Lanzar: `bash run_scripts/run_EU_850.sh` (luego EU_950 y EU_670), o `run_all.sh`.

Si se cambia algo en las plantillas: `python3 tools/make_mixes.py && python3 tools/make_inis.py && python3 tools/make_run_scripts.py && python3 tools/verify_inis.py`.

## Disco

Medido con dos corridas completas de prueba (Coin a 850 km con p = 0,3 y Ntx 8; TP12 a 950 km con Ntx 8) y con las
corridas actuales a 670 km. Por corrida: CSV de 0,6 MB (Ntx 1) a 5,8 MB (Ntx 8 a 950 km); `.sca` ~0,9 MB; sin `.vec`.

| | Por escenario | Los tres |
|---|---:|---:|
| Con las plantillas originales (parámetros y vectores grabados) | ~70–75 GB | ~210–225 GB |
| Con esta configuración | **~8–9 GB** | **~25–27 GB** |

Cabe en el espacio libre actual (~55 GB). Cada `run_ini` se detiene si quedan menos de 10 GB (`MIN_FREE_GB`).

## Notas del simulador (no modificado)

- **La moneda saca sus números del RNG del tráfico.** `Ter_Dlk_KiWan.cc:1195` usa `bernoulli(coindOdds)` sin índice de
  RNG, es decir, el RNG 0 (tráfico y tiempos), mientras que el sorteo SF/TP usa el RNG 1. Con la moneda, la secuencia de
  tráfico ya no es la misma que en el baseline sin moneda con la misma semilla. No sesga el resultado, pero añade
  variabilidad a la comparación. Para usar el RNG 1, como el sorteo: `bernoulli(coindOdds, 1)`.
- El aviso `undisposed object: (omnetpp::cOutVector) ...` al final de cada corrida ya aparecía antes y no afecta a los resultados.
