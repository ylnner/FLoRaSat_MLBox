"""
Configuracion general: rutas, combinaciones SF/TP, receptor e hiperparametros.

Lo propio del MLP de politica con memoria (entradas, salidas, alpha de la loss) esta en policy_config.py.

La densidad N (numero de nodos de la simulacion) NO se fija aqui: cada script la recibe por parametro (--N) y la pasa a las
funciones de rutas de abajo. La carpeta de datos se puede cambiar tambien por parametro (--raw_dir).

Los datos se leen de las carpetas ya existentes de mlp_simple y nueva_data_mezcla (no se copian: el disco esta lleno).
"""
import os

# ---------------------------------------------------------------- rutas
MODEL_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT      = os.path.dirname(MODEL_DIR)
PROJECT   = os.path.dirname(ROOT)

def raw_dir(N):
    #return f"/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP/results/{str_n(N)}/SFTP_TransmissionStatistics/repetitions"
    #return f"/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP_EuropeAsia/results/{str_n(N)}/SFTP_TransmissionStatistics/repetitions"
    return f"/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP_EuropeAsia/results/{str_n(N)}/SFTP_TransmissionStatistics/repetitions"

def str_n(N):
    return f"N_{N}"

def results_dir(N, *sub, create=True):
    """
    Carpeta de resultados para la densidad N: 9_My_MLP_policy_nprev_alpha/resultados/N_<N>/<sub>
    create=False solo devuelve la ruta, sin crearla (para leer resultados que pueden no existir).
    """
    path = os.path.join(MODEL_DIR, "resultados", str_n(N), *sub)
    if create:
        os.makedirs(path, exist_ok=True)
    return path


SEEDS = list(range(10))

# ---------------------------------------------------------------- combinaciones SF / TP
# Clase c = 3 * (SF - 10) + (TP - 12), c = 0..8
SF_VALUES   = (10, 11, 12)
TP_VALUES   = (12, 13, 14)
COMBOS      = [(sf, tp) for sf in SF_VALUES for tp in TP_VALUES]
N_COMBOS    = len(COMBOS)
COMBO_NAMES = [f"SF{sf}_TP{tp}" for sf, tp in COMBOS]

# Entradas del modelo que salen del CSV
#INPUTS = ["dopplerShift", "elevSat", "latDev", "longDev", "alt"]
INPUTS = ["dopplerShift", "elevSat", "latDev", "longDev"]

# ---------------------------------------------------------------- receptor del satelite (LoRaReceiver.cc, sin la regla R2)
ELEV_MASK        = 10.0                                         # con elevSat < 10 grados el paquete nunca llega
SENS_DBM         = {10: -133.0, 11: -135.0, 12: -137.0}         # sensibilidad por SF
TOA_S            = {10: 0.411648, 11: 0.823296, 12: 1.646592}   # tiempo en el aire (s), BW 125 kHz, CR 4/5
PREAMBLE_SYMBOLS = 2                                            # tolerancia: un interferente que acaba en los 2 primeros simbolos no mata

# nonOrthDelta[SF_x - 7][SF_j - 7]: diferencia de potencia minima (dB) para que x sobreviva a j
NON_ORTH_DELTA = [[  1,  -8,  -9,  -9,  -9,  -9],
                  [-11,   1, -11, -12, -13, -13],
                  [-15, -13,   1, -13, -14, -15],
                  [-19, -18, -17,   1, -17, -18],
                  [-22, -22, -21, -20,   1, -20],
                  [-25, -25, -25, -24, -23,   1]]

# Energia de RF de una transmision (mJ) = tiempo en el aire (s) * potencia (mW)
ENERGY_MJ = [TOA_S[sf] * 10 ** (tp / 10) for sf, tp in COMBOS]

# ---------------------------------------------------------------- entrenamiento
HIDDEN   = (64, 32)
DROPOUT  = 0.1
LR       = 1e-3
PATIENCE = 30
