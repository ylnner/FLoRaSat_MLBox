"""
Genera los .ini de lazo cerrado de robustez (SF/TP) a partir de los .ini N = 1000 de Test_SF_TP/1000_devices/
(copiados en templates_N1000/).

Escenarios (3) x metodos (7) = 21 archivos .ini, todos con N = 1000:
    EU_670   dispositivos de Europa (set ML), satelite a 670 km: MISMA orbita que el lazo cerrado actual (control)
    EU_850   dispositivos de Europa (set ML), satelite a 850 km (borde del rango de entrenamiento 600-850 km)
    EU_950   dispositivos de Europa (set ML), satelite a 950 km (fuera del rango de entrenamiento)
Orbitas: las mismas que Test_KD/Robustez_closed_loop (design_orbits.py). A 850 / 950 km la meanAnomaly 106 deja al
satelite, a mitad de la simulacion, en la misma latitud que a 670 km con MA 105. Los dispositivos y estaciones de
Test_SF_TP son identicos (mismo md5) a los de Test_KD, asi que esa geometria vale igual.

Metodos:
    Test_MLP_Policy_SFTP_alpha.ini      MLP de politica con memoria, alpha = 0.98, SIN raan (7 entradas)
    Test_SF_603010_TP12_SFTP.ini        sorteo 60/30/10, TP 12
    Test_SF_603010_TP13_SFTP.ini        sorteo 60/30/10, TP 13
    Test_SF_603010_TP14_SFTP.ini        sorteo 60/30/10, TP 14
    Test_SF_603010_TP14_SFTP_Coin.ini   60/30/10 TP 14 con moneda (coinOdds 0.05 ... 0.5)
    Test_SF_603010_TP14_SFTP_FV.ini     60/30/10 TP 14, primera oportunidad visible
    Test_SF_603010_TP14_SFTP_RV.ini     60/30/10 TP 14, oportunidad visible al azar

Todo lo demas (MAC, PHY, trafico, semillas, raan 85-125, Ntx 1-8, duracion) queda IGUAL que en las plantillas.
Solo se cambian estas lineas, y cada cambio comprueba que la linea original aparece exactamente una vez:
    altitude, stats_altitude, meanAnomaly, epochDay, baseDay, include de dispositivos y estaciones, result-dir,
    outputDir de los CSV, output-scalar-file / output-vector-file, **.vector-recording = false y se agrega
    **.param-recording = false. Ninguno de los dos cambia la simulacion: solo dejan de escribirse los .vec y los
    parametros del .sca (ningun script de graficos ni de GIFs los lee; los GIFs salen solo de los CSV y los graficos
    de los CSV + escalares del .sca, que se siguen grabando).
Correcciones respecto a las plantillas:
    a) outputDir de los baselines incluye Ntx_${myntx} (y coin_${coin_odds} en Coin). El nombre del CSV solo lleva
       split, alt, raan y seed: sin esto los Ntx 1..8 (y los 5 valores de la moneda) escriben el MISMO CSV.
    b) Coin: numTerminals = 1000 (la plantilla tenia 10, de prueba).
    c) mixFile: los 6 baselines leen mixes/mixes_603010_tp_robust.csv de esta carpeta (filas para 670, 850 y 950;
       la plantilla de Coin usaba una ruta "../mixes/..." que no existe desde Test_SF_TP/).
    d) MLP: modelo y scaler de alpha = 0.98 (sin raan) en lugar de kappa 50.

Rutas (la carpeta se copia a <FLoRaSat>/simulations/Test_SF_TP/Robustness_closed_loop_SFTP/; los .sh hacen cd a Test_SF_TP/):
    include, output-scalar-file, output-vector-file   relativos a la carpeta del .ini
    outputDir (CSV) y mixFile                          relativos a la carpeta de trabajo Test_SF_TP/

python3 make_inis.py
"""
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                              # Robustness_closed_loop_SFTP/
TEMPLATES = os.path.join(HERE, "templates_N1000")
FOLDER_NAME = "Robustness_closed_loop_SFTP"                 # nombre de la carpeta dentro de Test_SF_TP/               
N = 1000

# Orbita de cada escenario (como Test_KD/Robustez_closed_loop). raan 85-125 se mantiene de la plantilla.
SCENARIOS = {
    "EU_670": dict(altitude=670, mean_anomaly=105.0, day=1.5),   # orbita del lazo cerrado actual
    "EU_850": dict(altitude=850, mean_anomaly=106.0, day=1.5),
    "EU_950": dict(altitude=950, mean_anomaly=106.0, day=1.5),
}

# Mixes de los baselines (relativo a Test_SF_TP/): lo escribe tools/make_mixes.py
MIX_FILE = f"{FOLDER_NAME}/mixes/mixes_603010_tp_robust.csv"

# Modelo nuevo: MLP de politica con memoria, alpha = 0.98, 7 entradas sin raan.
# Salen de 9_My_MLP_policy_nprev_alpha/resultados/N_1000/alpha_0.98/best_seed/ (export_best_policy.py):
#     mlp_policy_N1000_alpha0.98_scripted.pt   -> se copia con el mismo nombre
#     scaler.json                              -> se copia como scaler_nprev_alpha0.98.json
ML_MODEL_DIR = "/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP/mlmodels/N_1000"
ML_MODEL     = f"{ML_MODEL_DIR}/mlp_policy_N1000_alpha0.98_scripted.pt"
ML_SCALER    = f"{ML_MODEL_DIR}/scaler_alpha0.98.json"

# Metodo -> plantilla, nombre del nuevo .ini, carpeta de .sca/.vec (en results/), subcarpeta de CSV, es baseline
METHODS = [
    dict(template="Test_MLP_Policy_SFTP_k50_nprev.ini", name="Test_MLP_Policy_SFTP_alpha.ini",
         results="MLP_Policy_nprev_alpha0.98", csv="MLP_Policy_nprev_alpha0.98/Ntx_${myntx}", baseline=False),
    dict(template="Test_SF_603010_TP12_SFTP.ini", name="Test_SF_603010_TP12_SFTP.ini",
         results="TP12_603010", csv="TP12_603010/Ntx_${myntx}", baseline=True),
    dict(template="Test_SF_603010_TP13_SFTP.ini", name="Test_SF_603010_TP13_SFTP.ini",
         results="TP13_603010", csv="TP13_603010/Ntx_${myntx}", baseline=True),
    dict(template="Test_SF_603010_TP14_SFTP.ini", name="Test_SF_603010_TP14_SFTP.ini",
         results="TP14_603010", csv="TP14_603010/Ntx_${myntx}", baseline=True),
    dict(template="Test_SF_603010_TP14_SFTP_Coin.ini", name="Test_SF_603010_TP14_SFTP_Coin.ini",
         results="TP14_603010_Coin", csv="TP14_603010_Coin/coin_${coin_odds}/Ntx_${myntx}", baseline=True),    
    dict(template="Test_SF_603010_TP13_SFTP_Coin.ini", name="Test_SF_603010_TP13_SFTP_Coin.ini",
         results="TP13_603010_Coin", csv="TP13_603010_Coin/coin_${coin_odds}/Ntx_${myntx}", baseline=True),           
    dict(template="Test_SF_603010_TP12_SFTP_Coin.ini", name="Test_SF_603010_TP12_SFTP_Coin.ini",
         results="TP12_603010_Coin", csv="TP12_603010_Coin/coin_${coin_odds}/Ntx_${myntx}", baseline=True),
    dict(template="Test_SF_603010_TP14_SFTP_FV.ini", name="Test_SF_603010_TP14_SFTP_FV.ini",
         results="TP14_603010_FV", csv="TP14_603010_FV/budget_${mybudget}/Ntx_${myntx}", baseline=True),
    dict(template="Test_SF_603010_TP14_SFTP_RV.ini", name="Test_SF_603010_TP14_SFTP_RV.ini",
         results="TP14_603010_RV", csv="TP14_603010_RV/budget_${mybudget}/Ntx_${myntx}", baseline=True),
]


def replace_line(text, pattern, new_line):
    """
    Input:
        text       contenido del .ini
        pattern    regex sobre la linea completa
        new_line   linea nueva
    Descripcion:
        Reemplaza la UNICA linea que cumple pattern; falla si hay 0 o mas de 1 coincidencias.
    Output:
        texto con la linea reemplazada
    """
    regex = re.compile(pattern, re.MULTILINE)
    matches = regex.findall(text)
    assert len(matches) == 1, f"patron {pattern!r}: {len(matches)} coincidencias (se esperaba 1)"
    return regex.sub(lambda m: new_line, text)


def header(scenario, cfg, method):
    return "\n".join([
        "# =====================================================================================================",
        f"# Robusteness closed-loop SF/TP - scenario {scenario}, N = {N}",        
        f"# Satellite: altitude {cfg['altitude']} km, meanAnomaly {cfg['mean_anomaly']}, epochDay = baseDay = {cfg['day']},",
        "#           raan 85-125 , 1 satellite.",
        "# Devices: Europe, set ML (devices/WorldWide-1000-ML.ini de Test_SF_TP).",
        "# MAC / PHY / traffic / seeds / Ntx: same to the template.",
        "# =====================================================================================================",
        "",
    ])


def build_ini(template_text, scenario, cfg, method):
    """
    Input:
        template_text   contenido de la plantilla N = 1000
        scenario        nombre del escenario (EU_670, EU_850, EU_950)
        cfg             dict con altitude, mean_anomaly y day
        method          dict de METHODS
    Descripcion:
        Aplica a la plantilla solo los cambios del escenario y las correcciones a-d (ver docstring del modulo).
    Output:
        texto del nuevo .ini
    """
    text = template_text
    base = f"{FOLDER_NAME}/{scenario}/N_{N}"

    # Salidas: CSV relativos a Test_SF_TP/, .sca/.vec relativos al .ini
    text = replace_line(text, r"^#?result-dir\s*=.*$", "result-dir = results   # sin uso: output-scalar/vector-file son explicitos")
    text = replace_line(text, r"^\*\.transmissionStatistics\.outputDir\s*=.*$",
                        f'*.transmissionStatistics.outputDir = "{base}/csv/{method["csv"]}"   # CSV por transmision (relativo a Test_SF_TP/)')
    text = replace_line(text, r"^\*\*\.vector-recording\s*=.*$",
                        "**.vector-recording = false           # sin .vec: graficos y GIFs salen de los CSV y del .sca")
    text = replace_line(text, r"^(\*\*\.vector-record-eventnumbers\s*=.*)$",
                        "**.vector-record-eventnumbers = true\n"
                        "**.param-recording = false            # no guarda los parametros en cada .sca (no cambia la simulacion)")

    # Orbita del escenario
    text = replace_line(text, r"^\*\*\.stats_altitude\s*=.*$", f"**.stats_altitude = {cfg['altitude']}")
    text = replace_line(text, r"^\*\.satellite\[\*\]\.NoradModule\.baseDay\s*=.*$",
                        f"*.satellite[*].NoradModule.baseDay  = {cfg['day']}      # igual a epochDay -> t = 0 en el epoch")
    text = replace_line(text, r"^\*\.satellite\[\*\]\.NoradModule\.epochDay\s*=.*$",
                        f"*.satellite[*].NoradModule.epochDay = {cfg['day']}")
    text = replace_line(text, r"^\*\.satellite\[\*\]\.NoradModule\.altitude\s*=.*$",
                        f"*.satellite[*].NoradModule.altitude 	= {cfg['altitude']}")
    text = replace_line(text, r"^\*\.satellite\[0\]\.NoradModule\.meanAnomaly\s*=.*$",
                        f"*.satellite[0].NoradModule.meanAnomaly  = {cfg['mean_anomaly']}")

    # Dispositivos y estaciones: el .ini queda en Test_SF_TP/<FOLDER>/<escenario>/N_1000/
    text = replace_line(text, r"^\*\*\.numTerminals\s*=.*$", f"**.numTerminals = {N}")
    text = replace_line(text, r"^include \.\./devices/WorldWide-1000-ML\.ini[ \t]*$", "include ../../../devices/WorldWide-1000-ML.ini")
    text = replace_line(text, r"^include \.\./stations/WorldWide-20\.ini[ \t]*$", "include ../../../stations/WorldWide-20.ini")

    if method["baseline"]:
        text = replace_line(text, r"^\*\.terminal\[\*\]\.dlk\.mac\.mixFile\s*=.*$",
                            f'*.terminal[*].dlk.mac.mixFile = "{MIX_FILE}"   # relativo a Test_SF_TP/ (alt 670, 850 y 950)')
    else:
        text = replace_line(text, r"^\*\.terminal\[\*\]\.dlk\.mac\.mlBoxMLP_Policy_SFTP\.modelPath\s*=.*$",
                            f'*.terminal[*].dlk.mac.mlBoxMLP_Policy_SFTP.modelPath = "{ML_MODEL}"   # alpha 0.98, sin raan')
        text = replace_line(text, r"^\*\.terminal\[\*\]\.dlk\.mac\.mlBoxMLP_Policy_SFTP\.scaler\s*=.*$",
                            f'*.terminal[*].dlk.mac.mlBoxMLP_Policy_SFTP.scaler = readJSON("{ML_SCALER}")')

    # Archivos .sca / .vec: mismo nombre de archivo, dentro de results/<metodo>/ (relativo al .ini)
    for kind in ("scalar", "vector"):
        regex = re.compile(rf"^output-{kind}-file\s*=\s*\S*/([^/\s]+)\s*$", re.MULTILINE)
        found = regex.findall(text)
        assert len(found) == 1, f"output-{kind}-file de {method['template']}: {len(found)}"
        text = regex.sub(lambda m: f"output-{kind}-file = results/{method['results']}/{m.group(1)}", text)

    return header(scenario, cfg, method) + text


def main():
    written = 0
    for scenario, cfg in SCENARIOS.items():
        out_dir = os.path.join(ROOT, scenario, f"N_{N}")
        os.makedirs(out_dir, exist_ok=True)
        for method in METHODS:
            with open(os.path.join(TEMPLATES, method["template"])) as fh:
                template_text = fh.read()
            with open(os.path.join(out_dir, method["name"]), "w") as fh:
                fh.write(build_ini(template_text, scenario, cfg, method))
            written += 1
    print(f"{written} .ini files in {ROOT}")


if __name__ == "__main__":
    main()
