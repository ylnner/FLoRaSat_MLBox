"""
Verificacion INDEPENDIENTE del escenario Europa + Asia (no importa make_devices.py, make_inis.py ni make_run_scripts.py;
lee los archivos generados y los compara con tools/design.py y con las plantillas originales de Test_SF_TP).

Comprueba:
  1. Dispositivos: 13 archivos, N_DEVICES terminales cada uno, deploymentRadius 0, dentro de la region, ninguna
     posicion repetida entre archivos y separacion >= 8 km entre dos dispositivos cualesquiera; >= 5 hotspots por mapa,
     cada uno con >= HOTSPOT_SIZE_MIN dispositivos;
     hay dispositivos en el mar; ningun mapa comparte hotspots con otro.
  2. .ini del dataset (12): contra su plantilla de 1000_devices solo cambian las claves permitidas; altitud sin cambio;
     raan, meanAnomaly, numTerminals, include, network, vector/param-recording con el valor esperado.
  3. .ini del lazo cerrado (27): idem contra Robustness_closed_loop_SFTP/EU_850.
  4. Sin fuga entre splits: dentro de cada generacion las RAAN de train / val / test son disjuntas y cada split usa su
     propio archivo de dispositivos; ninguna corrida del dataset comparte CSV ni .sca con otra.
  5. Mixes: loadMix encuentra EXACTAMENTE una fila para cada corrida (split, alt, raan, seed) del dataset y de los
     baselines del lazo cerrado.
  6. Geometria: cada paso ve dispositivos y sim-time-limit de cada raan esta entre 1 y 25 s despues del fin del paso.
  7. Scripts: todo .ini lanzado existe y todo .ini generado se lanza.

Uso:  python3 verify.py      -> imprime FALLOS: 0 si todo esta bien
"""
import csv
import difflib
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import design                                                                    # noqa: E402
from orbit_model import sat_ecef, elevation, subpoint                            # noqa: E402

TEST_SF_TP = "/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP"   # plantillas: SOLO lectura
GENERATION_TEMPLATE_DIR = os.path.join(TEST_SF_TP, "1000_devices")
CLOSED_LOOP_TEMPLATE_DIR = os.path.join(TEST_SF_TP, "Robustness_closed_loop_SFTP", "EU_850", "N_1000")
CLOSED_LOOP_DIR = os.path.join(ROOT, "Robustness_closed_loop_SFTP")

COLLISION_KEYS = {
    "*.satellite[*].phyDSL.radio.receiver.enableCollisionOverlap": "false",
    "*.satellite[*].phyDSL.radio.receiver.minCollisionOverlap": "0s",
}
COLLISION_KEYS["**.ttxStart_min"] = "1.7s"     # no es de colisiones del satelite, pero se exige igual en los 39 .ini
GENERATION_ALLOWED_KEYS = set(COLLISION_KEYS) | {
    "network", "result-dir", "*.transmissionStatistics.outputDir", "**.vector-recording", "**.param-recording",
    "sim-time-limit", "*.satellite[0].NoradModule.raan", "*.satellite[0].NoradModule.meanAnomaly", "**.numTerminals",
    "include", "output-scalar-file", "output-vector-file",
}
CLOSED_LOOP_ALLOWED_KEYS = {
    "**.ttxStart_min", "network", "*.transmissionStatistics.outputDir", "**.stats_altitude", "sim-time-limit",
    "*.satellite[*].NoradModule.altitude", "*.satellite[0].NoradModule.raan", "*.satellite[0].NoradModule.meanAnomaly",
    "**.numTerminals", "include", "*.terminal[*].dlk.mac.mlBoxMLP_Policy_SFTP.modelPath",
    "*.terminal[*].dlk.mac.mlBoxMLP_Policy_SFTP.scaler",
}

failures = []


def check(condition, message):
    """
    Input:
        condition   bool
        message     str
    Descripcion:
        Registra un fallo si condition es falsa.
    Output:
        (ninguno)
    """
    if not condition:
        failures.append(message)
        print("  FALLO:", message)


# ---------------------------------------------------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------------------------------------------------
def read_devices(path):
    """
    Input:
        path    str: .ini de dispositivos
    Descripcion:
        Lee cada terminal (indice, radio, lat, lon, comentario).
    Output:
        dict terminal -> {"radius", "lat", "lon", "comment"}
    """
    devices = {}
    for line in open(path):
        match = re.match(r"^\*\.terminal\[(\d+)\]\.mob\.(\w+)\s*=\s*([-\d.]+)\s*(#.*)?$", line.strip())
        if not match:
            continue
        terminal, field, value, comment = int(match.group(1)), match.group(2), float(match.group(3)), match.group(4)
        entry = devices.setdefault(terminal, {})
        if field == "deploymentRadius":
            entry["radius"] = value
        elif field == "centerLatitude":
            entry["lat"] = value
        elif field == "centerLongitude":
            entry["lon"] = value
            entry["comment"] = (comment or "").lstrip("# ").strip()
    return devices


def ini_value(text, key):
    """
    Input:
        text    str: .ini
        key     str: clave exacta (antes del '=')
    Descripcion:
        Valor de la unica linea activa con esa clave, sin comentario.
    Output:
        str
    """
    values = []
    for line in text.splitlines():
        if line.strip().startswith("#") or "=" not in line:
            continue
        left, right = line.split("=", 1)
        if left.strip() == key:
            values.append(right.split("#")[0].strip())
    if len(values) != 1:
        raise ValueError(f"{key}: {len(values)} lineas")
    return values[0]


def iteration_values(value):
    """
    Input:
        value   str: p. ej. "${myraan = 85, 143}" o "${949s, 1339s ! myraan}" o "999s"
    Descripcion:
        Lista de valores de una iteracion (o el valor solo).
    Output:
        lista de str
    """
    match = re.match(r"^\$\{(.*)\}$", value.strip())
    if not match:
        return [value.strip()]
    body = match.group(1).split("!")[0]
    if re.match(r"^\s*\w+\s*=", body):
        body = body.split("=", 1)[1]
    return [item.strip() for item in body.split(",")]


def line_key(line):
    """
    Input:
        line    str
    Descripcion:
        Clave de una linea de .ini para comparar con la plantilla: "include", la clave antes del '=', "#" para
        comentarios y "" para lineas vacias.
    Output:
        str
    """
    stripped = line.strip()
    if stripped == "":
        return ""
    if stripped.startswith("#"):
        return "#"
    if stripped.startswith("include "):
        return "include"
    return stripped.split("=", 1)[0].strip()


def changed_keys(template_text, new_text):
    """
    Input:
        template_text, new_text     str
    Descripcion:
        Claves de todas las lineas que difieren entre plantilla y .ini nuevo (agregadas o quitadas).
    Output:
        set de str
    """
    keys = set()
    for line in difflib.unified_diff(template_text.splitlines(), new_text.splitlines(), lineterm="", n=0):
        if line.startswith(("---", "+++", "@@")):
            continue
        keys.add(line_key(line[1:]))
    return keys


def load_mixes(path):
    """
    Input:
        path    str
    Descripcion:
        Cuenta las filas por (split, alt, raan, seed) como las busca Ter_Dlk_KiWan::loadMix.
    Output:
        dict clave -> lista de filas
    """
    rows = {}
    with open(path) as f:
        for row in csv.DictReader(f):
            key = (row["split"], int(row["alt"]), int(row["raan"]), int(row["seed"]))
            rows.setdefault(key, []).append(row)
    return rows


# ---------------------------------------------------------------------------------------------------------------------
# 1. Dispositivos
# ---------------------------------------------------------------------------------------------------------------------
def verify_devices():
    print("1. Dispositivos")
    expected = [f"EuropeAsia-{design.N_DEVICES}-G{g}-{s}.ini" for g in design.GENERATIONS for s in design.SPLITS]
    expected.append(f"EuropeAsia-{design.N_DEVICES}-ML.ini")
    region = design.REGION

    all_lat, all_lon, all_file = [], [], []
    for name in expected:
        path = os.path.join(ROOT, "devices", name)
        check(os.path.exists(path), f"falta devices/{name}")
        if not os.path.exists(path):
            continue
        devices = read_devices(path)
        check(sorted(devices) == list(range(design.N_DEVICES)), f"{name}: terminales no son 0..{design.N_DEVICES - 1}")
        check(all(d.get("radius") == 0.0 for d in devices.values()), f"{name}: deploymentRadius != 0")
        lat = np.array([d["lat"] for d in devices.values()])
        lon = np.array([d["lon"] for d in devices.values()])
        inside = ((lat >= region["lat_min"]) & (lat <= region["lat_max"]) & (lon >= region["lon_min"]) & (lon <= region["lon_max"]))
        check(inside.all(), f"{name}: {np.sum(~inside)} dispositivos fuera de la region")
        hotspot_sizes = {}
        for d in devices.values():
            if d["comment"].startswith("hotspot:"):
                hotspot_sizes[d["comment"]] = hotspot_sizes.get(d["comment"], 0) + 1
        check(len(hotspot_sizes) >= 5, f"{name}: {len(hotspot_sizes)} hotspots (< 5)")
        small = {label: size for label, size in hotspot_sizes.items() if size < design.HOTSPOT_SIZE_MIN}
        check(not small, f"{name}: hotspots con < {design.HOTSPOT_SIZE_MIN} dispositivos {small}")
        ships = sum(1 for d in devices.values() if d["comment"].startswith("ocean"))
        check(ships > 0, f"{name}: sin dispositivos en el mar")
        all_lat += list(lat)
        all_lon += list(lon)
        all_file += [name] * len(lat)

    positions = list(zip(np.round(all_lat, 3), np.round(all_lon, 3)))
    check(len(set(positions)) == len(positions), f"posiciones repetidas: {len(positions) - len(set(positions))}")

    # separacion minima global: vecinos por celdas de 0.25 grados
    lat, lon = np.radians(np.array(all_lat)), np.radians(np.array(all_lon))
    cells = {}
    for i, (a, b) in enumerate(zip(all_lat, all_lon)):
        cells.setdefault((int(np.floor(a / 0.25)), int(np.floor(b / 0.25))), []).append(i)
    min_distance = np.inf
    for (row, col), members in cells.items():
        neighbours = []
        for d_row in (-1, 0, 1):
            for d_col in (-2, -1, 0, 1, 2):
                neighbours += cells.get((row + d_row, col + d_col), [])
        neighbours = np.array(neighbours)
        for i in members:
            others = neighbours[neighbours != i]
            if len(others) == 0:
                continue
            h = (np.sin((lat[others] - lat[i]) / 2) ** 2
                 + np.cos(lat[i]) * np.cos(lat[others]) * np.sin((lon[others] - lon[i]) / 2) ** 2)
            min_distance = min(min_distance, (2 * 6371.0 * np.arcsin(np.sqrt(h))).min())
    check(min_distance >= design.MIN_SEPARATION_KM, f"separacion minima {min_distance:.2f} km < {design.MIN_SEPARATION_KM}")

    hotspot_names = {}
    for map_id, spec in design.HOTSPOT_MAPS.items():
        for name, _, _, _ in spec["hotspots"]:
            hotspot_names.setdefault(name, []).append(map_id)
    shared = {name: maps for name, maps in hotspot_names.items() if len(maps) > 1}
    check(not shared, f"hotspots compartidos entre mapas: {shared}")
    print(f"   {len(positions)} dispositivos en {len(expected)} archivos, separacion minima {min_distance:.2f} km")


# ---------------------------------------------------------------------------------------------------------------------
# 2 y 4. Dataset
# ---------------------------------------------------------------------------------------------------------------------
def verify_generation():
    print("2/4/5/6. Dataset")
    mixes = load_mixes(os.path.join(ROOT, "mixes", "mixes.csv"))
    used_mix_keys = set()
    csv_names, sca_names = set(), set()

    for generation, spec in design.GENERATIONS.items():
        raans_by_split = {}
        for split in design.SPLITS:
            name = f"Test_SFTP_DS_Generation_{generation}_{split}.ini"
            path = os.path.join(ROOT, name)
            check(os.path.exists(path), f"falta {name}")
            if not os.path.exists(path):
                continue
            text = open(path).read()
            template = open(os.path.join(GENERATION_TEMPLATE_DIR, name)).read()

            extra = changed_keys(template, text) - GENERATION_ALLOWED_KEYS - {"", "#"}
            check(not extra, f"{name}: cambian claves no permitidas {extra}")
            check(ini_value(text, "network") == "Florasat.Test_SF_TP_EuropeAsia.Florasat_Individual_Sats", f"{name}: network")
            check(int(float(ini_value(text, "*.satellite[*].NoradModule.altitude"))) == spec["alt"], f"{name}: altitud")
            check(ini_value(text, "*.satellite[*].NoradModule.altitude") ==
                  ini_value(template, "*.satellite[*].NoradModule.altitude"), f"{name}: altitud distinta a la plantilla")
            check(float(ini_value(text, "*.satellite[0].NoradModule.meanAnomaly")) == spec["mean_anomaly"], f"{name}: MA")
            check(ini_value(text, "**.numTerminals") == str(design.N_DEVICES), f"{name}: numTerminals")
            check(ini_value(text, "**.vector-recording") == "false", f"{name}: vector-recording")
            check(ini_value(text, "**.param-recording") == "false", f"{name}: param-recording")
            check(ini_value(text, "**.scalar-recording") == "true", f"{name}: scalar-recording")
            check(ini_value(text, "**.train_or_test") == f'"{split}"', f"{name}: train_or_test")
            for key, value in COLLISION_KEYS.items():
                check(ini_value(text, key) == value, f"{name}: {key} != {value}")
            check(ini_value(text, "**.Ntx") == ini_value(template, "**.Ntx"), f"{name}: Ntx")

            raans = [int(r) for r in iteration_values(ini_value(text, "*.satellite[0].NoradModule.raan"))]
            check(raans == design.generation_raans(generation)[split], f"{name}: raan {raans}")
            raans_by_split[split] = raans
            sim_times = iteration_values(ini_value(text, "sim-time-limit"))
            check(len(sim_times) == len(raans), f"{name}: sim-time-limit no tiene un valor por raan")

            includes = re.findall(r"^include (\S+)", text, flags=re.MULTILINE)
            expected_devices = f"devices/EuropeAsia-{design.N_DEVICES}-G{generation}-{split}.ini"
            check(includes == [expected_devices, "stations/WorldWide-20.ini"], f"{name}: include {includes}")
            for include in includes:
                check(os.path.exists(os.path.join(ROOT, include)), f"{name}: no existe {include}")
            mix_file = ini_value(text, "*.terminal[*].dlk.mac.mixFile").strip('"')
            check(mix_file == "mixes/mixes.csv", f"{name}: mixFile {mix_file}")

            repeat = int(ini_value(text, "repeat"))
            output_dir = ini_value(text, "*.transmissionStatistics.outputDir").strip('"')
            sca_pattern = ini_value(text, "output-scalar-file")
            for raan in raans:
                for seed in range(repeat):
                    key = (split, spec["alt"], raan, seed)
                    check(len(mixes.get(key, [])) == 1, f"{name}: {len(mixes.get(key, []))} filas de mixes para {key}")
                    used_mix_keys.add(key)
                    csv_name = f"{output_dir}/SFTP_TransmissionStatistics_{split}_alt_{spec['alt']}_raan_{raan}_seed_{seed}.csv"
                    check(csv_name not in csv_names, f"CSV repetido {csv_name}")
                    csv_names.add(csv_name)
                    sca = sca_pattern.replace("${myraan}", str(raan)).replace("${configname}", "General").replace("${repetition}", str(seed))
                    check(sca not in sca_names, f".sca repetido {sca}")
                    sca_names.add(sca)

            verify_pass_times(name, spec["alt"], spec["mean_anomaly"], spec["direction"], raans, sim_times,
                              os.path.join(ROOT, expected_devices))

        all_raans = raans_by_split["train"] + raans_by_split["val"] + raans_by_split["test"]
        check(len(set(all_raans)) == len(all_raans) == 6, f"G{generation}: RAAN repetidas entre splits {raans_by_split}")

    check(set(mixes) == used_mix_keys, f"mixes.csv tiene {len(set(mixes) - used_mix_keys)} filas sin usar")
    print(f"   {len(csv_names)} corridas, CSV y .sca unicos, mixes {len(used_mix_keys)} filas usadas")


def verify_pass_times(name, alt, mean_anomaly, direction, raans, sim_times, device_file):
    """
    Input:
        name                    str: .ini (para el mensaje)
        alt, mean_anomaly       float
        direction               str
        raans, sim_times        listas paralelas
        device_file             str
    Descripcion:
        Para cada raan: algun dispositivo ve al satelite y el sim-time-limit cae entre 1 y 25 s despues del ultimo
        instante visible del paso (propagador independiente del de make_inis: mismo orbit_model, criterio propio).
    Output:
        (ninguno)
    """
    devices = read_devices(device_file)
    lat = np.array([d["lat"] for d in devices.values()])
    lon = np.array([d["lon"] for d in devices.values()])
    t = np.arange(0.0, 4000.0, 1.0)
    for raan, sim_time in zip(raans, sim_times):
        sat = sat_ecef(t, alt, raan, mean_anomaly)
        sub_lat, _ = subpoint(sat)
        visible = elevation(sat[:, None, :], lat[None, :], lon[None, :]) >= design.ELEVATION_MASK_DEG
        check(visible.any(), f"{name}: raan {raan} no ve ningun dispositivo")
        if not visible.any():
            continue
        if direction == "ascending":
            # dispositivos del paso: los que ven al satelite antes del apice; cada uno hasta el fin de su primer tramo
            apex = int(np.argmax(sub_lat))
            in_pass = visible[: apex + 1].any(axis=0)
            padded = np.vstack([visible[:, in_pass], np.zeros((1, in_pass.sum()), bool)])
            first = padded.argmax(axis=0)
            first_gap = np.array([first[j] + np.argmin(padded[first[j]:, j]) for j in range(padded.shape[1])])
            last = t[first_gap.max() - 1]
        else:
            stop = int(np.argmax(sub_lat <= -40.0))
            last = t[: stop + 1][visible[: stop + 1].any(axis=1)][-1]
        limit = float(sim_time.rstrip("s"))
        check(1.0 <= limit - last <= 25.0, f"{name}: raan {raan} sim-time {limit:.0f} s y fin de paso {last:.0f} s")


# ---------------------------------------------------------------------------------------------------------------------
# 3. Lazo cerrado
# ---------------------------------------------------------------------------------------------------------------------
def verify_closed_loop():
    print("3/5/6. Lazo cerrado")
    mixes = load_mixes(os.path.join(CLOSED_LOOP_DIR, "mixes", "mixes_603010_tp_robust.csv"))
    raans = design.closed_loop_raans()
    templates = sorted(f for f in os.listdir(CLOSED_LOOP_TEMPLATE_DIR) if f.endswith(".ini"))
    output_dirs = set()

    for alt in design.CLOSED_LOOP["alts"]:
        folder = os.path.join(CLOSED_LOOP_DIR, f"EA_{alt}", f"N_{design.N_DEVICES}")
        present = sorted(f for f in os.listdir(folder) if f.endswith(".ini")) if os.path.isdir(folder) else []
        check(present == templates, f"EA_{alt}: .ini {present} != plantillas {templates}")
        sim_times = None
        for name in present:
            text = open(os.path.join(folder, name)).read()
            template = open(os.path.join(CLOSED_LOOP_TEMPLATE_DIR, name)).read()
            extra = changed_keys(template, text) - CLOSED_LOOP_ALLOWED_KEYS - {"", "#"}
            check(not extra, f"EA_{alt}/{name}: cambian claves no permitidas {extra}")
            check(int(ini_value(text, "*.satellite[*].NoradModule.altitude")) == alt, f"EA_{alt}/{name}: altitud")
            check(int(ini_value(text, "**.stats_altitude")) == alt, f"EA_{alt}/{name}: stats_altitude")
            check(float(ini_value(text, "*.satellite[0].NoradModule.meanAnomaly")) == design.CLOSED_LOOP["mean_anomaly"],
                  f"EA_{alt}/{name}: MA")
            check([int(r) for r in iteration_values(ini_value(text, "*.satellite[0].NoradModule.raan"))] == raans,
                  f"EA_{alt}/{name}: raan")
            check(ini_value(text, "**.numTerminals") == str(design.N_DEVICES), f"EA_{alt}/{name}: numTerminals")
            check(ini_value(text, "**.vector-recording") == "false", f"EA_{alt}/{name}: vector-recording")
            for key, value in COLLISION_KEYS.items():
                check(ini_value(text, key) == value, f"EA_{alt}/{name}: {key} != {value}")
            includes = re.findall(r"^include (\S+)", text, flags=re.MULTILINE)
            check(includes == [f"../../../devices/EuropeAsia-{design.N_DEVICES}-ML.ini", "../../../stations/WorldWide-20.ini"],
                  f"EA_{alt}/{name}: include {includes}")
            for include in includes:
                check(os.path.exists(os.path.normpath(os.path.join(folder, include))), f"EA_{alt}/{name}: no existe {include}")
            output_dir = ini_value(text, "*.transmissionStatistics.outputDir").strip('"')
            check(output_dir.startswith(f"Robustness_closed_loop_SFTP/EA_{alt}/N_{design.N_DEVICES}/csv/"),
                  f"EA_{alt}/{name}: outputDir {output_dir}")
            check(output_dir not in output_dirs, f"outputDir repetido {output_dir}")
            output_dirs.add(output_dir)
            sim_times = iteration_values(ini_value(text, "sim-time-limit"))
            check(len(sim_times) == len(raans), f"EA_{alt}/{name}: sim-time-limit no tiene un valor por raan")

            split = ini_value(text, "**.train_or_test").strip('"')
            if split != "ml_prob_policy":
                mix_file = ini_value(text, "*.terminal[*].dlk.mac.mixFile").strip('"')
                check(mix_file == "Robustness_closed_loop_SFTP/mixes/mixes_603010_tp_robust.csv", f"EA_{alt}/{name}: mixFile")
                for raan in raans:
                    for seed in design.SEEDS:
                        count = len(mixes.get((split, alt, raan, seed), []))
                        check(count == 1, f"EA_{alt}/{name}: {count} filas de mixes para {(split, alt, raan, seed)}")
            else:
                model = ini_value(text, "*.terminal[*].dlk.mac.mlBoxMLP_Policy_SFTP.modelPath").strip('"')
                check(os.path.exists(model), f"EA_{alt}/{name}: no existe el modelo {model}")

        if sim_times:
            verify_pass_times(f"EA_{alt}", alt, design.CLOSED_LOOP["mean_anomaly"], design.CLOSED_LOOP["direction"],
                              raans, sim_times, os.path.join(ROOT, "devices", f"EuropeAsia-{design.N_DEVICES}-ML.ini"))
    print(f"   {len(output_dirs)} .ini con outputDir unico")


# ---------------------------------------------------------------------------------------------------------------------
# 7. Scripts
# ---------------------------------------------------------------------------------------------------------------------
def verify_scripts():
    print("7. Scripts")
    launched = set()
    for base, _, files in os.walk(os.path.join(ROOT, "sh_scripts")):
        for name in files:
            launched |= set(re.findall(r'-f "([^"$]+\.ini)"', open(os.path.join(base, name)).read()))
    for base, _, files in os.walk(os.path.join(CLOSED_LOOP_DIR, "run_scripts")):
        for name in files:
            launched |= set(re.findall(r'^run_ini "([^"]+)"', open(os.path.join(base, name)).read(), flags=re.MULTILINE))

    generated = {f for f in os.listdir(ROOT) if f.startswith("Test_SFTP_DS_Generation_") and f.endswith(".ini")}
    for alt in design.CLOSED_LOOP["alts"]:
        folder = f"Robustness_closed_loop_SFTP/EA_{alt}/N_{design.N_DEVICES}"
        generated |= {f"{folder}/{f}" for f in os.listdir(os.path.join(ROOT, folder)) if f.endswith(".ini")}
    for ini in launched:
        check(os.path.exists(os.path.join(ROOT, ini)), f"script lanza un .ini que no existe: {ini}")
    check(generated <= launched, f".ini que ningun script lanza: {sorted(generated - launched)}")
    print(f"   {len(launched)} .ini lanzados")


def main():
    verify_devices()
    verify_generation()
    verify_closed_loop()
    verify_scripts()
    print(f"\nFALLOS: {len(failures)}")


if __name__ == "__main__":
    main()
