"""
Genera los .ini del escenario Europa + Asia (N = 2000) a partir de las plantillas originales (solo se leen):

    Dataset (12 .ini, en la raiz de Test_SF_TP_EuropeAsia/):
        Test_SFTP_DS_Generation_<g>_<split>.ini     <- Test_SF_TP/1000_devices/Test_SFTP_DS_Generation_<g>_<split>.ini
    Lazo cerrado (3 escenarios x 9 metodos = 27 .ini):
        Robustness_closed_loop_SFTP/EA_<alt>/N_2000/<metodo>.ini   <- Test_SF_TP/Robustness_closed_loop_SFTP/EU_850/N_1000/

Solo se cambian estas lineas; cada cambio comprueba que la linea original aparece exactamente una vez:
    network (paquete Test_SF_TP_EuropeAsia), result-dir / outputDir (N_2000), sim-time-limit, raan, meanAnomaly,
    numTerminals (N), include de dispositivos y estaciones, **.vector-recording = false y **.param-recording = false.
    Colisiones en el satelite: enableCollisionOverlap = false y minCollisionOverlap = 0s explicitos en todos los .ini
    (el lazo cerrado ya los trae de la plantilla; en el dataset se agregan despues de meanAnomaly).
    **.ttxStart_min = 1.7s en todos los .ini (antes de ttxStart_max): evita el choque fin de ventana / ultima copia.
    Dataset: se agrega output-scalar-file / output-vector-file (en las plantillas los .sca de todos los .ini se llamaban
    General-<run>.sca y se sobrescribian entre splits y generaciones).
    Lazo cerrado: altitude, stats_altitude, cabecera y ruta del modelo del MLP (provisional, ver README).
Todo lo demas (MAC, PHY, trafico, semillas, Ntx, mixFile, moneda, FV / RV) queda identico a la plantilla.

sim-time-limit, por RAAN (iteracion paralela ${... ! myraan}): con la orbita y los dispositivos de cada .ini
(orbit_model.py), el ultimo instante en que algun dispositivo ve al satelite dentro del paso, mas SIM_END_MARGIN_S
(redondeado hacia arriba a ...9 s, como 1199 s).
    - Pasos descendentes: empiezan a ~78 N (MA 99-100) y el paso termina cuando el ultimo dispositivo del sur deja de verlo.
    - Paso ascendente (G2): el paso termina cuando deja de ver al satelite el ultimo dispositivo que empezo a verlo
      antes del apice (82 N); los que lo ven por primera vez despues del apice ya estan del otro lado (segundo paso).

Uso:  python3 make_inis.py
"""
import math
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                                 # Test_SF_TP_EuropeAsia/
sys.path.insert(0, HERE)
import design                                                                # noqa: E402
from orbit_model import sat_ecef, elevation, subpoint                        # noqa: E402

TEST_SF_TP = "/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP"   # plantillas: SOLO lectura
GENERATION_TEMPLATE_DIR = os.path.join(TEST_SF_TP, "1000_devices")
CLOSED_LOOP_TEMPLATE_DIR = os.path.join(TEST_SF_TP, "Robustness_closed_loop_SFTP", "EU_850", "N_1000")
CLOSED_LOOP_DIR = os.path.join(ROOT, "Robustness_closed_loop_SFTP")

NETWORK_LINE = "network = Florasat.Test_SF_TP_EuropeAsia.Florasat_Individual_Sats"
N_FOLDER = f"N_{design.N_DEVICES}"
DESCENDING_END_LATITUDE = -40.0            # mas alla no hay dispositivos (region desde 5 N)
TIME_STEP_S = 1.0
MAX_TIME_S = 4000.0

CLOSED_LOOP_METHODS = (
    "Test_MLP_Policy_SFTP_alpha.ini",
    "Test_SF_603010_TP12_SFTP.ini",
    "Test_SF_603010_TP13_SFTP.ini",
    "Test_SF_603010_TP14_SFTP.ini",
    "Test_SF_603010_TP14_SFTP_FV.ini",
    "Test_SF_603010_TP14_SFTP_RV.ini",
    "Test_SF_603010_TP14_SFTP_Coin.ini",
    "Test_SF_603010_TP13_SFTP_Coin.ini",
    "Test_SF_603010_TP12_SFTP_Coin.ini",
)
COLLISION_LINES = (
    "*.satellite[*].phyDSL.radio.receiver.enableCollisionOverlap = false\n"
    "*.satellite[*].phyDSL.radio.receiver.minCollisionOverlap \t= 0s"
)                                          # explicitas aunque sean los valores por defecto de LoRaReceiver.ned
MODEL_DIR = "/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP_EuropeAsia/mlmodels/N_1000"


# ---------------------------------------------------------------------------------------------------------------------
# Reemplazos con comprobacion
# ---------------------------------------------------------------------------------------------------------------------
TTX_START_MIN_LINE = (
    "**.ttxStart_min = 1.7s                         # > ToA maximo (SF12, 1.647 s): la 1ra copia de un mensaje nuevo no puede\n"
    "                                               # salir mientras la radio sigue enviando la ultima del anterior (con Ntx = 8\n"
    "                                               # el fin de ventana de 100 s puede caer en plena copia -> cRuntimeError\n"
    "                                               # 'Received frame from upper layer while already transmitting')"
)


def add_ttx_start_min(text):
    """
    Input:
        text    str: contenido del .ini
    Descripcion:
        Agrega **.ttxStart_min = 1.7s justo antes de **.ttxStart_max (la plantilla usa el default de 0 s).
    Output:
        str: texto nuevo
    """
    if re.search(r"^\*\*\.ttxStart_min", text, flags=re.MULTILINE):
        raise ValueError("la plantilla ya define ttxStart_min")
    return replace_line(text, r"^\*\*\.ttxStart_max = 3s\s*$", lambda m: TTX_START_MIN_LINE + "\n" + m.group(0),
                        "ttxStart_min (antes de ttxStart_max)")


def replace_line(text, pattern, new_line, label):
    """
    Input:
        text        str: contenido del .ini
        pattern     str: regex de UNA linea completa (se usa con re.MULTILINE)
        new_line    str o funcion(match) -> str: linea nueva
        label       str: nombre del cambio para el mensaje de error
    Descripcion:
        Reemplaza la linea que cumple pattern; falla si no aparece exactamente una vez.
    Output:
        str: texto nuevo
    """
    matches = list(re.finditer(pattern, text, flags=re.MULTILINE))
    if len(matches) != 1:
        raise ValueError(f"{label}: se esperaba 1 linea y hay {len(matches)} (patron {pattern!r})")
    match = matches[0]
    replacement = new_line(match) if callable(new_line) else new_line
    return text[:match.start()] + replacement + text[match.end():]


def replace_text(text, old, new, label):
    """
    Input:
        text, old, new  str
        label           str
    Descripcion:
        Reemplazo literal que debe aparecer exactamente una vez.
    Output:
        str
    """
    count = text.count(old)
    if count != 1:
        raise ValueError(f"{label}: se esperaba 1 aparicion de {old!r} y hay {count}")
    return text.replace(old, new)


# ---------------------------------------------------------------------------------------------------------------------
# Duracion de la simulacion
# ---------------------------------------------------------------------------------------------------------------------
def read_device_positions(path):
    """
    Input:
        path    str: archivo .ini de dispositivos
    Descripcion:
        Lee centerLatitude / centerLongitude de cada terminal.
    Output:
        (lat, lon) arrays de float
    """
    text = open(path).read()
    lat = np.array([float(x) for x in re.findall(r"centerLatitude\s*=\s*([-\d.]+)", text)])
    lon = np.array([float(x) for x in re.findall(r"centerLongitude\s*=\s*([-\d.]+)", text)])
    return lat, lon


def pass_end_time(alt, mean_anomaly, raan, direction, lat, lon):
    """
    Input:
        alt, mean_anomaly, raan     float: orbita (epochDay = baseDay = 1.5)
        direction                   str: "descending" o "ascending"
        lat, lon                    arrays: dispositivos
    Descripcion:
        Ultimo instante del paso en que algun dispositivo ve al satelite con elevacion >= mascara.
        - Descendente: el paso termina cuando el subsatelite llega a DESCENDING_END_LATITUDE (mas al sur no hay
          dispositivos); se toma el ultimo instante con algun dispositivo visible.
        - Ascendente (G2): el satelite sube hasta el apice (82 N con inclinacion 98) y baja por el otro lado del planeta.
          Los dispositivos del norte lo siguen viendo de forma continua al pasar por el polo, asi que el paso termina
          cuando deja de verlo el ultimo dispositivo que empezo a verlo ANTES del apice. Los que lo ven por primera vez
          despues del apice ya estan del otro lado (segundo paso) y no alargan la simulacion.
    Output:
        float: segundos desde el inicio de la simulacion
    """
    t = np.arange(0.0, MAX_TIME_S, TIME_STEP_S)
    sat = sat_ecef(t, alt, raan, mean_anomaly)
    sub_lat, _ = subpoint(sat)
    visible = elevation(sat[:, None, :], lat[None, :], lon[None, :]) >= design.ELEVATION_MASK_DEG
    if not visible.any():
        raise ValueError(f"Ningun dispositivo ve al satelite (raan {raan})")

    if direction == "descending":
        beyond = np.where(sub_lat <= DESCENDING_END_LATITUDE)[0]
        if len(beyond) == 0:
            raise ValueError(f"El paso no termina antes de {MAX_TIME_S} s (raan {raan})")
        seen_times = t[: beyond[0] + 1][visible[: beyond[0] + 1].any(axis=1)]
        return float(seen_times[-1])

    apex = int(np.argmax(sub_lat))
    last_end = None
    for device in np.where(visible[: apex + 1].any(axis=0))[0]:
        first = int(np.argmax(visible[:, device]))
        stop = np.where(~visible[first:, device])[0]
        if len(stop) == 0:
            raise ValueError(f"El dispositivo {device} sigue visible al final de {MAX_TIME_S} s (raan {raan})")
        end = t[first + stop[0] - 1]
        last_end = end if last_end is None else max(last_end, end)
    return float(last_end)


def round_up_to_9(seconds):
    """
    Input:
        seconds     float
    Descripcion:
        Redondea hacia arriba a un valor terminado en 9 (estilo 1199 s, 899 s, 749 s de las plantillas).
    Output:
        int
    """
    return int(math.ceil((seconds + 1) / 10.0) * 10 - 1)


def simulation_time(alt, mean_anomaly, raans, direction, device_file):
    """
    Input:
        alt, mean_anomaly   float
        raans               lista de int: las RAAN del .ini, en el orden de ${myraan = ...}
        direction           str
        device_file         str: archivo .ini de dispositivos del .ini
    Descripcion:
        sim-time-limit de cada RAAN: su fin de paso mas SIM_END_MARGIN_S, redondeado a ...9 s. Con una sola RAAN es un
        valor fijo; con varias es una iteracion paralela a myraan (${a, b, ... ! myraan}), igual que seed-0-mt con
        repetition: no agrega corridas, solo da a cada RAAN su propia duracion.
    Output:
        (str: valor de sim-time-limit para el .ini, dict raan -> sim-time en s, dict raan -> fin de paso en s)
    """
    lat, lon = read_device_positions(device_file)
    ends = {}
    limits = {}
    for raan in raans:
        ends[raan] = pass_end_time(alt, mean_anomaly, raan, direction, lat, lon)
        limits[raan] = round_up_to_9(ends[raan] + design.SIM_END_MARGIN_S)

    if len(raans) == 1:
        value = f"{limits[raans[0]]}s"
    else:
        value = "${" + ", ".join(f"{limits[raan]}s" for raan in raans) + " ! myraan}"
    return value, limits, ends


# ---------------------------------------------------------------------------------------------------------------------
# Dataset
# ---------------------------------------------------------------------------------------------------------------------
def generation_ini(generation, split):
    """
    Input:
        generation  int: 1..4
        split       str: train / val / test
    Descripcion:
        Lee la plantilla de 1000_devices y aplica los cambios del escenario Europa + Asia.
    Output:
        (str: contenido del .ini, dict con los valores usados)
    """
    spec = design.GENERATIONS[generation]
    raans = design.generation_raans(generation)[split]
    device_name = f"EuropeAsia-{design.N_DEVICES}-G{generation}-{split}.ini"
    sim_time, sim_limits, pass_ends = simulation_time(spec["alt"], spec["mean_anomaly"], raans, spec["direction"],
                                                      os.path.join(ROOT, "devices", device_name))

    template = os.path.join(GENERATION_TEMPLATE_DIR, f"Test_SFTP_DS_Generation_{generation}_{split}.ini")
    text = open(template).read()
    if not text.endswith("\n"):
        text += "\n"

    header = (
        "# =====================================================================================================\n"
        f"# Dataset generation {generation} ({split}) - Europe + Asia, N = {design.N_DEVICES}\n"
        f"# Satellite: altitude {spec['alt']} km, {spec['direction']} pass, meanAnomaly {spec['mean_anomaly']}, "
        f"raan {', '.join(str(r) for r in raans)}.\n"
        f"# Devices: devices/{device_name} (hotspot map G{generation}).\n"
        f"# Template: Test_SF_TP/1000_devices/Test_SFTP_DS_Generation_{generation}_{split}.ini; generated by tools/make_inis.py.\n"
        "# =====================================================================================================\n"
    )
    text = header + text

    text = replace_line(text, r"^network = Florasat\.Test_SF_TP\.Florasat_Individual_Sats\s*$", NETWORK_LINE, "network")
    text = replace_line(text, r"^# Output -> results/N_500\s*$", f"# Output -> results/{N_FOLDER}", "comentario output")
    text = replace_line(text, r"^result-dir = results/N_1000.*$",
                        f"result-dir = results/{N_FOLDER}   # .sca (sin .vec)", "result-dir")
    text = replace_line(text, r'^\*\.transmissionStatistics\.outputDir = "results/N_1000/SFTP_TransmissionStatistics"(.*)$',
                        lambda m: f'*.transmissionStatistics.outputDir = "results/{N_FOLDER}/SFTP_TransmissionStatistics"{m.group(1)}',
                        "outputDir")
    text = replace_line(text, r"^\*\*\.vector-recording = true.*$",
                        "**.vector-recording = false   # sin .vec: el entrenamiento solo usa los CSV de transmisiones\n"
                        "**.param-recording = false    # .sca sin parametros (mucho mas chico); los escalares se graban igual",
                        "vector-recording")
    text = replace_line(text, r"^(sim-time-limit\s*=\s*)\S+.*$",
                        lambda m: f"{m.group(1)}{sim_time}   # por raan: ultimo dispositivo visible del paso + ~{design.SIM_END_MARGIN_S:.0f} s",
                        "sim-time-limit")
    text = replace_line(text, r"^(\*\.satellite\[0\]\.NoradModule\.raan\s*=\s*)\$\{myraan.*$",
                        lambda m: f"{m.group(1)}${{myraan \t= {', '.join(str(r) for r in raans)}}}", "raan")
    text = replace_line(text, r"^(\*\.satellite\[0\]\.NoradModule\.meanAnomaly\s*=\s*)\S+.*$",
                        lambda m: f"{m.group(1)}{spec['mean_anomaly']}\n\n\n{COLLISION_LINES}", "meanAnomaly + colisiones")
    text = add_ttx_start_min(text)
    text = replace_line(text, r"^\*\*\.numTerminals = 1000\s*$", f"**.numTerminals = {design.N_DEVICES}", "numTerminals")
    text = replace_line(text, rf"^include \.\./devices/WorldWide-1000-{split}\.ini\s*$", f"include devices/{device_name}",
                        "include dispositivos")
    text = replace_line(text, r"^include \.\./stations/WorldWide-20\.ini\s*$", "include stations/WorldWide-20.ini",
                        "include estaciones")

    output_name = f"results/{N_FOLDER}/G{generation}_{split}/sftp_ds_gen{generation}_{split}-raan-${{myraan}}-${{configname}}-${{repetition}}"
    text += (
        "\n\n######################\n"
        "# Settinf output folder (un .sca por corrida; antes todos se llamaban General-<run>.sca y se sobrescribian)\n"
        f"output-scalar-file = {output_name}.sca\n"
        f"output-vector-file = {output_name}.vec\n"
    )
    values = {"alt": spec["alt"], "mean_anomaly": spec["mean_anomaly"], "raans": raans, "sim_time": sim_time,
              "sim_limits": sim_limits, "pass_ends": pass_ends, "devices": device_name}
    return text, values


# ---------------------------------------------------------------------------------------------------------------------
# Lazo cerrado
# ---------------------------------------------------------------------------------------------------------------------
def closed_loop_ini(method, alt, sim_time):
    """
    Input:
        method      str: nombre del .ini (CLOSED_LOOP_METHODS)
        alt         int: 670 / 850 / 950
        sim_time    str: valor de sim-time-limit del escenario (iteracion paralela a myraan)
    Descripcion:
        Lee la plantilla de Robustness_closed_loop_SFTP/EU_850 y la adapta al escenario EA_<alt>.
    Output:
        str
    """
    raans = design.closed_loop_raans()
    mean_anomaly = design.CLOSED_LOOP["mean_anomaly"]
    scenario = f"EA_{alt}"
    text = open(os.path.join(CLOSED_LOOP_TEMPLATE_DIR, method)).read()

    old_header = re.match(r"^(# =+\n(?:#.*\n)*?# =+\n)", text)
    if old_header is None:
        raise ValueError(f"{method}: no se encontro la cabecera")
    new_header = (
        "# =====================================================================================================\n"
        f"# Robusteness closed-loop SF/TP - scenario {scenario}, N = {design.N_DEVICES}\n"
        f"# Satellite: altitude {alt} km, meanAnomaly {mean_anomaly}.0, epochDay = baseDay = 1.5,\n"
        f"#           raan {', '.join(str(r) for r in raans)} (Europe -> Japan), 1 satellite.\n"
        f"# Devices: Europe + Asia, set ML (devices/EuropeAsia-{design.N_DEVICES}-ML.ini, hotspot map CL).\n"
        "# MAC / PHY / traffic / seeds / Ntx: same to the template (Test_SF_TP/Robustness_closed_loop_SFTP/EU_850).\n"
        "# =====================================================================================================\n"
    )
    text = new_header + text[old_header.end():]

    text = replace_line(text, r"^network = Florasat\.Test_SF_TP\.Florasat_Individual_Sats\s*$", NETWORK_LINE, "network")
    text = replace_text(text, "Robustness_closed_loop_SFTP/EU_850/N_1000/",
                        f"Robustness_closed_loop_SFTP/{scenario}/{N_FOLDER}/", "outputDir")
    text = replace_line(text, r"^(\*\*\.stats_altitude\s*=\s*)850\s*$", lambda m: f"{m.group(1)}{alt}", "stats_altitude")
    text = replace_line(text, r"^(sim-time-limit\s*=\s*)\S+.*$",
                        lambda m: f"{m.group(1)}{sim_time}   # por raan: ultimo dispositivo visible del paso + ~{design.SIM_END_MARGIN_S:.0f} s",
                        "sim-time-limit")
    text = replace_line(text, r"^(\*\.satellite\[\*\]\.NoradModule\.altitude\s*=\s*)850\s*$",
                        lambda m: f"{m.group(1)}{alt}", "altitude")
    text = replace_line(text, r"^(\*\.satellite\[0\]\.NoradModule\.raan\s*=\s*)\$\{myraan.*$",
                        lambda m: f"{m.group(1)}${{myraan = {', '.join(str(r) for r in raans)}}}", "raan")
    text = replace_line(text, r"^(\*\.satellite\[0\]\.NoradModule\.meanAnomaly\s*=\s*)\S+.*$",
                        lambda m: f"{m.group(1)}{mean_anomaly}.0", "meanAnomaly")
    text = replace_line(text, r"^\*\*\.numTerminals = 1000\s*$", f"**.numTerminals = {design.N_DEVICES}", "numTerminals")
    text = add_ttx_start_min(text)
    text = replace_line(text, r"^include \.\./\.\./\.\./devices/WorldWide-1000-ML\.ini\s*$",
                        f"include ../../../devices/EuropeAsia-{design.N_DEVICES}-ML.ini", "include dispositivos")
    replace_line(text, r"^include \.\./\.\./\.\./stations/WorldWide-20\.ini\s*$", "", "include estaciones (sin cambio)")
    replace_line(text, r"^\*\.satellite\[\*\]\.phyDSL\.radio\.receiver\.enableCollisionOverlap = false\s*$", "",
                 "enableCollisionOverlap (ya false en la plantilla)")
    replace_line(text, r"^\*\.satellite\[\*\]\.phyDSL\.radio\.receiver\.minCollisionOverlap\s*=\s*0s\s*$", "",
                 "minCollisionOverlap (ya 0s en la plantilla)")
    replace_line(text, r"^\*\*\.vector-recording = false.*$", "", "vector-recording (ya false)")
    replace_line(text, r"^\*\*\.param-recording = false.*$", "", "param-recording (ya false)")

    if method == "Test_MLP_Policy_SFTP_alpha.ini":
        text = replace_line(text, r'^(\*\.terminal\[\*\]\.dlk\.mac\.mlBoxMLP_Policy_SFTP\.modelPath = )".*$',
                            lambda m: f'{m.group(1)}"{MODEL_DIR}/mlp_policy_N1000_alpha0.98_scripted.pt"   '
                                      "# PROVISIONAL: modelo de Europa N = 1000; reemplazar por el reentrenado en Europa + Asia",
                            "modelPath")
        text = replace_line(text, r'^(\*\.terminal\[\*\]\.dlk\.mac\.mlBoxMLP_Policy_SFTP\.scaler = )readJSON\(".*$',
                            lambda m: f'{m.group(1)}readJSON("{MODEL_DIR}/scaler_alpha0.98.json")   # PROVISIONAL (ver modelPath)',
                            "scaler")
    return text


def main():
    print("Dataset:")
    for generation in design.GENERATIONS:
        for split in design.SPLITS:
            text, values = generation_ini(generation, split)
            path = os.path.join(ROOT, f"Test_SFTP_DS_Generation_{generation}_{split}.ini")
            with open(path, "w") as f:
                f.write(text)
            ends = ", ".join(f"{raan}: {values['pass_ends'][raan]:.0f} -> {values['sim_limits'][raan]} s" for raan in values["raans"])
            print(f"  G{generation} {split:5s} alt {values['alt']}  MA {values['mean_anomaly']:3d}  (raan: fin de paso -> sim-time) {ends}")

    print("Lazo cerrado:")
    device_file = os.path.join(ROOT, "devices", f"EuropeAsia-{design.N_DEVICES}-ML.ini")
    for alt in design.CLOSED_LOOP["alts"]:
        sim_time, sim_limits, ends = simulation_time(alt, design.CLOSED_LOOP["mean_anomaly"], design.closed_loop_raans(),
                                                     design.CLOSED_LOOP["direction"], device_file)
        folder = os.path.join(CLOSED_LOOP_DIR, f"EA_{alt}", N_FOLDER)
        os.makedirs(folder, exist_ok=True)
        for method in CLOSED_LOOP_METHODS:
            with open(os.path.join(folder, method), "w") as f:
                f.write(closed_loop_ini(method, alt, sim_time))
        ends_text = ", ".join(f"{raan}: {ends[raan]:.0f} -> {sim_limits[raan]} s" for raan in design.closed_loop_raans())
        print(f"  EA_{alt}  (raan: fin de paso -> sim-time) {ends_text}")


if __name__ == "__main__":
    main()
