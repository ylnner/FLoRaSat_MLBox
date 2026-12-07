# Test_SF_TP_EuropeAsia - escenario Europa + Asia, N = 1200

Copia del flujo de `Test_SF_TP` con dispositivos en Europa + Asia, hotspots y barcos. Se genera aqui (ClaudeSFTP);
para simular se copia la carpeta a `FLoRaSat_MLBox/simulations/` (las plantillas de `Test_SF_TP` solo se leen).
Fuente unica de verdad: `tools/design.py` (RAAN, altitudes, splits, hotspots, composicion, N).

## Regenerar (en este orden)
    cd tools
    python3 make_devices.py            # devices/EuropeAsia-1200-G{1..4}-{train,val,test}.ini, -ML.ini (~1 min)
    python3 ../mixes/generate_mixes.py # mixes/mixes.csv (dataset; copia del script original, solo cambia SIMS)
    python3 make_mixes_closed_loop.py  # Robustness_closed_loop_SFTP/mixes/mixes_603010_tp_robust.csv
    python3 make_inis.py               # 12 .ini del dataset + 27 del lazo cerrado (sim-time por RAAN)
    python3 make_run_scripts.py        # sh_scripts/ y Robustness_closed_loop_SFTP/run_scripts/
    python3 verify.py                  # verificacion independiente -> "FALLOS: 0"
    python3 plot_devices.py            # figuras/device_maps_N1200.png

## Diseno
| Gen | Alt | MA | Paso | Train | Val | Test | Hotspots (5 x 144 dispositivos) |
|---|---|---|---|---|---|---|---|
| G1 | 600 | 99  | desc. | 85, 143, 172, 230 | 114 | 201 | London, Tehran, Delhi, Bangkok, Tokyo |
| G2 | 850 | 348 | asc.  | 315, 344, 42, 71  | 13  | 286 | Paris, Moscow, Riyadh, Dhaka, Beijing |
| G3 | 740 | 100 | desc. | 99, 128, 186, 215 | 244 | 157 | Madrid, Baghdad, Mumbai, Chengdu, Osaka |
| G4 | 700 | 100 | desc. | 78, 136, 165, 223 | 194 | 107 | Milan, Dubai, Kolkata, Hanoi, Busan |
| CL | 670 / 850 / 950 | 99 | desc. | 89, 118, 147, 176, 205, 234 (EA_670, EA_850, EA_950) | | | Amsterdam, Jeddah, Bangalore, Wuhan, Sapporo |

Composicion por archivo (1200 dispositivos):
- 60 % hotspots: 5 ciudades x 144 dispositivos (un hotspot necesita >= 100), gaussiana de sigma 60 km, solo tierra.
- 30 % entre los hotspots: uniforme en area sobre tierra firme de la region (sin Africa).
- 10 % barcos: 13 rutas maritimas con dispersion de 25 km, solo mar.

Cada split usa su propio archivo (13 archivos, 15 600 posiciones distintas, >= 8 km entre si: sin fuga entre splits).
Los hotspots de train / val / test de una generacion se colocan por turnos, para que los tres tengan la misma forma.

## Cambios respecto de las plantillas
- `**.numTerminals = 1200`; salidas en `results/N_1200/` y `Robustness_closed_loop_SFTP/EA_<alt>/N_1200/`.
- `**.vector-recording = false`, `**.param-recording = false` (los analisis usan CSV + escalares del .sca).
- Dataset: `output-scalar-file` explicito (antes todos los .sca se llamaban `General-<run>.sca` y se pisaban).
- `sim-time-limit = ${... ! myraan}`: por RAAN, ultimo dispositivo visible del paso + ~10 s.
  G2 (ascendente): termina cuando deja de verlo el ultimo dispositivo que empezo a verlo antes del apice (82 N); los que
  lo ven por primera vez despues del apice estan del otro lado del polo (segundo paso). Validado con FLoRaSat (2600 s).
  Mascara de 10 grados (la del simulador): en Qtenv el footprint dibujado llega al horizonte y parece cubrir mas tiempo.
- `**.ttxStart_min = 1.7s` (antes el default de 0 s): con Ntx = 8 el fin de la ventana de 100 s podia caer en plena ultima
  copia (SF12, 1.647 s) y la 1ra copia del mensaje siguiente abortaba la corrida ('Received frame from upper layer while
  already transmitting'). Scripts con `opp_runall -b 1`: una corrida que aborte no arrastra a las demas.
- MLP del lazo cerrado: PROVISIONAL, apunta al modelo de Europa N = 1000 (`mlmodels/N_1000`); reemplazar por el reentrenado.

## Otros
- `_archivo_N1000/`: version N = 1000 (5 x 120), sin uso. `_archivo_N2000/`: version N = 2000 (7 hotspots + 8 concentraciones chicas), sin uso.
- `_backup_borrador/`: el borrador previo de `Test_SFTP_DS_Generation_1_test.ini`.
- `ResultsPilotoCorto/` y `tools/analisis_piloto.py`: pilotos Ntx 1..8 (G1 test, raan 201).
