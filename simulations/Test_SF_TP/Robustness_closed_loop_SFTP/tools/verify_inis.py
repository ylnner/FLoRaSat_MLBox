"""
Verificacion INDEPENDIENTE de los .ini de robustez SF/TP (no importa make_inis.py; tiene su propia tabla de lo esperado).

Comprueba, para los 21 .ini (3 escenarios x 7 metodos):
  1. Existen todos y no hay .ini de sobra.
  2. Contra su plantilla: solo cambian las claves permitidas; todo lo demas (MAC, PHY, trafico, semillas, Ntx, moneda,
     FV / RV) es identico linea a linea.
  3. Valores: altitude, stats_altitude, meanAnomaly, epochDay == baseDay == 1.5, raan 85-125, numTerminals 1000,
     Ntx 1..8, 10 semillas, sim-time-limit 749 s, param-recording y vector-recording false, scalar-recording true, modelo y scaler de alpha 0.98.
  4. Archivos referenciados (con la carpeta ya copiada en Test_SF_TP/): dispositivos y estaciones existen y el archivo de
     dispositivos tiene >= 1000 terminales; mixFile existe. El modelo y el scaler se informan (aun no migrados).
  5. Mixes: para cada baseline, loadMix encuentra EXACTAMENTE una fila para cada (split, alt, raan, seed), con
     SF 60/30/10 y la TP del split.
  6. Salidas: expandiendo TODAS las variables de iteracion, cada corrida tiene su propio CSV, .sca y .vec (sin
     colisiones dentro de un .ini ni entre .ini).
  7. Geometria: con la orbita del .ini, el satelite pasa sobre los dispositivos en cada raan (propagador validado de
     Test_KD/Robustez_closed_loop/tools/orbit_model.py, solo se importa).

Uso:  python3 verify_inis.py      -> imprime FALLOS: 0 si todo esta bien
"""
import csv
import itertools
import json
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                             # Robustez_closed_loop_SFTP/
TEST_SF_TP = "/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP"   # solo lectura
TEMPLATE_DIR = os.path.join(TEST_SF_TP, "1000_devices")                  # plantillas ORIGINALES (no la copia)
FOLDER_NAME = "Robustness_closed_loop_SFTP"
FINAL_DIR = os.path.join(TEST_SF_TP, FOLDER_NAME)                        # donde quedara la carpeta

from orbit_model import sat_ecef, elevation

EXPECTED_SCENARIOS = {"EU_670": (670, 105.0), "EU_850": (850, 106.0), "EU_950": (950, 106.0)}

# nuevo .ini -> (plantilla, split de loadMix o None, TP del split, variables extra de iteracion)
EXPECTED_METHODS = {
    "Test_MLP_Policy_SFTP_alpha.ini":    ("Test_MLP_Policy_SFTP_k50_nprev.ini", None, None),
    "Test_SF_603010_TP12_SFTP.ini":      ("Test_SF_603010_TP12_SFTP.ini", "no_ml_603010_tp12", 12),
    "Test_SF_603010_TP13_SFTP.ini":      ("Test_SF_603010_TP13_SFTP.ini", "no_ml_603010_tp13", 13),
    "Test_SF_603010_TP14_SFTP.ini":      ("Test_SF_603010_TP14_SFTP.ini", "no_ml_603010_tp14", 14),
    "Test_SF_603010_TP14_SFTP_Coin.ini": ("Test_SF_603010_TP14_SFTP_Coin.ini", "no_ml_603010_tp14", 14),
    "Test_SF_603010_TP14_SFTP_FV.ini":   ("Test_SF_603010_TP14_SFTP_FV.ini", "no_ml_603010_tp14", 14),
    "Test_SF_603010_TP14_SFTP_RV.ini":   ("Test_SF_603010_TP14_SFTP_RV.ini", "no_ml_603010_tp14", 14),
    "Test_SF_603010_TP13_SFTP_Coin.ini": ("Test_SF_603010_TP13_SFTP_Coin.ini", "no_ml_603010_tp13", 13),
    "Test_SF_603010_TP12_SFTP_Coin.ini": ("Test_SF_603010_TP12_SFTP_Coin.ini", "no_ml_603010_tp12", 12),
}

# Claves que pueden cambiar respecto a la plantilla (todo lo demas debe ser identico)
ALLOWED_KEYS = {"result-dir", "*.transmissionStatistics.outputDir", "**.stats_altitude",
                "*.satellite[*].NoradModule.baseDay", "*.satellite[*].NoradModule.epochDay",
                "*.satellite[*].NoradModule.altitude", "*.satellite[0].NoradModule.meanAnomaly",
                "**.numTerminals", "include", "*.terminal[*].dlk.mac.mixFile",
                "*.terminal[*].dlk.mac.mlBoxMLP_Policy_SFTP.modelPath",
                "*.terminal[*].dlk.mac.mlBoxMLP_Policy_SFTP.scaler",
                "output-scalar-file", "output-vector-file", "**.param-recording", "**.vector-recording"}

ML_MODEL  = os.path.join(TEST_SF_TP, "mlmodels/N_1000/mlp_policy_N1000_alpha0.98_scripted.pt")
ML_SCALER = os.path.join(TEST_SF_TP, "mlmodels/N_1000/scaler_alpha0.98.json")
# Entradas que hoy exige Transmission_Predictor_MLP_Policy_SFTP.cc (expectedInputs, NUM_INPUTS = 8)
CPP_EXPECTED_INPUTS = ["dopplerShift", "elevSat", "latDev", "longDev", "alt", "raan", "vis_idx", "n_prev"]

failures, warnings = [], []


def check(cond, msg):
    if not cond:
        failures.append(msg)


def strip_comment(line):
    """Quita el comentario '#' de una linea (los .ini no usan '#' dentro de valores)."""
    return line.split("#", 1)[0].rstrip()


def entries(text):
    """
    Input:
        text    contenido de un .ini
    Descripcion:
        Lista de (clave, valor) de las lineas efectivas (sin comentarios ni lineas vacias). Los include se devuelven
        como ("include", ruta).
    Output:
        lista de tuplas
    """
    out = []
    for raw in text.splitlines():
        line = strip_comment(raw).strip()
        if not line:
            continue
        if line.startswith("include "):
            out.append(("include", line.split(None, 1)[1]))
        elif "=" in line:
            key, value = line.split("=", 1)
            out.append((key.strip(), value.strip()))
        else:
            out.append((line, None))
    return out


def as_dict(items):
    d = {}
    for key, value in items:
        if key != "include":
            d[key] = value
    return d


def iter_values(value):
    """'${name = a, b, c}' -> (name, [a, b, c]); un valor fijo -> (None, [value])."""
    m = re.fullmatch(r"\$\{\s*(\w+)\s*=\s*([^}]*)\}", value)
    if not m:
        return None, [value]
    return m.group(1), [v.strip() for v in m.group(2).split(",")]


def expand(template, variables):
    """Reemplaza ${var} por su valor en un nombre de archivo."""
    return re.sub(r"\$\{(\w+)\}", lambda m: str(variables[m.group(1)]), template)


def load_devices(path):
    """Latitudes y longitudes del archivo de dispositivos (centerLatitude / centerLongitude por terminal)."""
    lat, lon = {}, {}
    with open(path) as fh:
        for line in fh:
            m = re.match(r"\*\.terminal\[(\d+)\]\.mob\.center(Latitude|Longitude)\s*=\s*([-\d.]+)", line)
            if m:
                (lat if m.group(2) == "Latitude" else lon)[int(m.group(1))] = float(m.group(3))
    ids = sorted(lat)
    return np.array([lat[i] for i in ids]), np.array([lon[i] for i in ids])


def load_mixes(path):
    rows = {}
    with open(path) as fh:
        for r in csv.DictReader(fh):
            key = (r["split"], int(r["alt"]), int(r["raan"]), int(r["seed"]))
            rows.setdefault(key, []).append(r)
    return rows


def main():
    # 1. archivos
    found = {os.path.relpath(os.path.join(d, f), ROOT) for d, _, fs in os.walk(ROOT) for f in fs
             if f.endswith(".ini") and "templates" not in d}
    expected = {f"{s}/N_1000/{m}" for s in EXPECTED_SCENARIOS for m in EXPECTED_METHODS}
    check(found == expected, f"[1] .ini faltantes {sorted(expected - found)} / de sobra {sorted(found - expected)}")
    print(f"[1] {len(found)} .ini encontrados ({len(expected)} esperados)")

    all_csv, all_sca = {}, {}
    mixes_cache = {}
    for scenario, (alt, ma) in EXPECTED_SCENARIOS.items():
        for name, (template_name, split, tp) in EXPECTED_METHODS.items():
            path = os.path.join(ROOT, scenario, "N_1000", name)
            if not os.path.exists(path):
                continue
            tag = f"{scenario}/{name}"
            text = open(path).read()
            new_items = entries(text)
            old_items = entries(open(os.path.join(TEMPLATE_DIR, template_name)).read())

            # 2. solo cambian las claves permitidas
            old_rest = [kv for kv in old_items if kv[0] not in ALLOWED_KEYS]
            new_rest = [kv for kv in new_items if kv[0] not in ALLOWED_KEYS]
            check(old_rest == new_rest, f"[2] {tag}: cambian lineas fuera de las permitidas")
            check(len(old_items) + 2 == len(new_items), f"[2] {tag}: numero de lineas efectivas inesperado")   # + result-dir (antes comentado) + param-recording

            # 3. valores
            d = as_dict(new_items)
            check(d.get("*.satellite[*].NoradModule.altitude") == str(alt), f"[3] {tag}: altitude")
            check(d.get("**.stats_altitude") == str(alt), f"[3] {tag}: stats_altitude")
            check(float(d.get("*.satellite[0].NoradModule.meanAnomaly", "nan")) == ma, f"[3] {tag}: meanAnomaly")
            check(d.get("*.satellite[*].NoradModule.epochDay") == d.get("*.satellite[*].NoradModule.baseDay") == "1.5",
                  f"[3] {tag}: epochDay / baseDay")
            check(d.get("*.satellite[*].NoradModule.epochYear") == d.get("*.satellite[*].NoradModule.baseYear") == "20",
                  f"[3] {tag}: epochYear / baseYear")
            check(iter_values(d.get("*.satellite[0].NoradModule.raan", ""))[1] == ["85", "95", "105", "115", "125"],
                  f"[3] {tag}: raan")
            check(d.get("**.numTerminals") == "1000", f"[3] {tag}: numTerminals")
            check(iter_values(d.get("**.Ntx", ""))[1] == [str(k) for k in range(1, 9)], f"[3] {tag}: Ntx")
            check(d.get("repeat") == "10", f"[3] {tag}: repeat")
            check(d.get("sim-time-limit") == "749s", f"[3] {tag}: sim-time-limit")
            check(d.get("**.param-recording") == "false", f"[3] {tag}: param-recording")
            check(d.get("**.vector-recording") == "false", f"[3] {tag}: vector-recording")
            check(d.get("**.scalar-recording") == "true", f"[3] {tag}: scalar-recording (los graficos usan el .sca)")
            if split is None:
                check(d.get("*.terminal[*].dlk.mac.mlBoxMLP_Policy_SFTP.modelPath") == f'"{ML_MODEL}"', f"[3] {tag}: modelPath")
                check(d.get("*.terminal[*].dlk.mac.mlBoxMLP_Policy_SFTP.scaler") == f'readJSON("{ML_SCALER}")', f"[3] {tag}: scaler")
            else:
                check(d.get("**.train_or_test") == f'"{split}"', f"[3] {tag}: train_or_test")
                check(d.get("*.terminal[*].dlk.mac.randomizeSF_TP") == "true", f"[3] {tag}: randomizeSF_TP")

            # 4. archivos referenciados (rutas relativas al .ini ya copiado en Test_SF_TP/)
            ini_final_dir = os.path.join(FINAL_DIR, scenario, "N_1000")
            includes = [v for k, v in new_items if k == "include"]
            check(includes == ["../../../devices/WorldWide-1000-ML.ini", "../../../stations/WorldWide-20.ini"],
                  f"[4] {tag}: include {includes}")
            for inc in includes:
                check(os.path.exists(os.path.normpath(os.path.join(ini_final_dir, inc))), f"[4] {tag}: no existe {inc}")

            # 5. mixes
            if split is not None:
                mix_rel = d["*.terminal[*].dlk.mac.mixFile"].strip('"')
                check(mix_rel.startswith(FOLDER_NAME + "/"), f"[5] {tag}: mixFile fuera de la carpeta")
                mix_local = os.path.join(ROOT, mix_rel[len(FOLDER_NAME) + 1:])
                check(os.path.exists(mix_local), f"[5] {tag}: no existe {mix_rel}")
                if mix_local not in mixes_cache:
                    mixes_cache[mix_local] = load_mixes(mix_local)
                mixes = mixes_cache[mix_local]
                for raan in (85, 95, 105, 115, 125):
                    for seed in range(10):
                        rows = mixes.get((split, alt, raan, seed), [])
                        ok = len(rows) == 1 and [float(rows[0][c]) for c in ("p_sf10", "p_sf11", "p_sf12")] == [0.6, 0.3, 0.1] \
                            and float(rows[0][f"p_tp{tp}"]) == 1.0
                        check(ok, f"[5] {tag}: mezcla de ({split}, {alt}, {raan}, {seed}) -> {len(rows)} filas")

            # 6. salidas: expandir todas las variables de iteracion
            variables = {}
            for key, value in new_items:
                if value is None:
                    continue
                var, values = iter_values(value)
                if var is not None:
                    variables[var] = values
            variables["repetition"] = [str(r) for r in range(10)]
            variables["configname"] = ["General"]
            out_csv = d["*.transmissionStatistics.outputDir"].strip('"')
            check(out_csv.startswith(f"{FOLDER_NAME}/{scenario}/N_1000/csv/"), f"[6] {tag}: outputDir fuera del escenario")
            split_name = d["**.train_or_test"].strip('"')
            names = list(variables)
            n_runs = 0
            for combo in itertools.product(*(variables[n] for n in names)):
                v = dict(zip(names, combo))
                n_runs += 1
                csv_name = (f"{expand(out_csv, v)}/SFTP_TransmissionStatistics_{split_name}"
                            f"_alt_{alt}_raan_{v['myraan']}_seed_{v['repetition']}.csv")
                check(csv_name not in all_csv, f"[6] colision CSV {csv_name}: {tag} y {all_csv.get(csv_name)}")
                all_csv[csv_name] = tag
                for kind in ("scalar", "vector"):
                    sca = os.path.normpath(os.path.join(scenario, "N_1000", expand(d[f"output-{kind}-file"], v)))
                    check(sca not in all_sca, f"[6] colision {kind} {sca}: {tag} y {all_sca.get(sca)}")
                    all_sca[sca] = tag
            expected_runs = 2000 if "Coin" in name else 400
            check(n_runs == expected_runs, f"[6] {tag}: {n_runs} corridas (se esperaban {expected_runs})")
    print(f"[2-6] {len(all_csv)} corridas, {len(all_csv)} CSV distintos, {len(all_sca)} .sca/.vec distintos")

    # 4b. modelo nuevo (aun no migrado): solo se informa
    for f in (ML_MODEL, ML_SCALER):
        if not os.path.exists(f):
            warnings.append(f"no existe aun {f} (copiarlo desde 9_My_MLP_policy_nprev_alpha/.../best_seed/)")
    if os.path.exists(ML_SCALER):
        inputs = json.load(open(ML_SCALER)).get("inputs")
        if inputs != CPP_EXPECTED_INPUTS:
            warnings.append(f"el scaler tiene inputs {inputs}, pero Transmission_Predictor_MLP_Policy_SFTP.cc exige "
                            f"{CPP_EXPECTED_INPUTS}: hay que adaptar el C++ a 7 entradas sin raan")

    # 4c. dispositivos
    lat, lon = load_devices(os.path.join(TEST_SF_TP, "devices", "WorldWide-1000-ML.ini"))
    check(len(lat) >= 1000, f"[4] dispositivos: {len(lat)} < 1000")

    # 7. geometria del paso con los valores del .ini
    t = np.arange(0, 750, 2.0)
    print("[7] geometria (raan 85..125): % de dispositivos que ven el satelite (>= 10 grados) en algun momento")
    for scenario, (alt, ma) in EXPECTED_SCENARIOS.items():
        seen = []
        for raan in (85, 95, 105, 115, 125):
            sat = sat_ecef(t[:, None], alt, raan, ma, epoch=(2020, 1.5))
            el = elevation(sat, lat[None, :], lon[None, :])
            frac = 100 * (el >= 10).any(axis=0).mean()
            seen.append(frac)
            check(frac >= 50, f"[7] {scenario} raan {raan}: solo {frac:.0f} % de dispositivos ven el satelite")
        print(f"    {scenario}: " + ", ".join(f"{s:.0f} %" for s in seen))

    print(f"\nAVISOS: {len(warnings)}")
    for w in warnings:
        print("  -", w)
    print(f"FALLOS: {len(failures)}")
    for f in failures[:40]:
        print("  -", f)


if __name__ == "__main__":
    main()
