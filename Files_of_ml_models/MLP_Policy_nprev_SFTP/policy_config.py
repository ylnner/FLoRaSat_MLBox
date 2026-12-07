"""
Configuracion propia del MLP de politica con memoria (9_My_MLP_policy_nprev_alpha).

Lo general (rutas, combinaciones SF/TP, receptor, hiperparametros de entrenamiento) esta en config.py.
"""
from config import COMBO_NAMES, INPUTS

# ---------------------------------------------------------------- entradas y salidas del MLP
# Entradas: las 5 variables locales del CSV (config.INPUTS, sin raan) + vis_idx (cuantas copias visibles del mismo
# mensaje hubo antes) + n_prev (cuantas veces el nodo ya transmitio el mensaje actual): 7 entradas.
# vis_idx la conoce el nodo y no depende de sorteos anteriores. n_prev SI depende de los sorteos de las copias anteriores
# del mismo mensaje: por eso la loss la trata con una recursion por mensaje (policy_loss.n_prev_distribution).
POLICY_INPUTS = INPUTS + ["vis_idx", "n_prev"]

# Estados de n_prev que ve la red: 0, 1 y "2 o mas" (se pasa min(n_prev, N_PREV_STATES - 1)).
# Con N_PREV_STATES = 1 la red no tiene memoria (n_prev siempre 0): sirve de control.
N_PREV_STATES = 3

# Salidas: 9 combinaciones SF/TP + "no transmitir"
N_ACTIONS    = 10
NO_TX        = 9
ACTION_NAMES = COMBO_NAMES + ["NO_TX"]

# ---------------------------------------------------------------- loss
# loss = (1 - alpha) * E - alpha * U   (E en mJ, U en mensajes unicos; ver la cabecera de policy_loss.py)
# alpha = 0.98: equivale a pagar hasta alpha / (1 - alpha) = 49 mJ por cada mensaje recibido de mas.
# Los valores utiles quedan cerca de 1 porque E (~5 mJ por mensaje) es mucho mayor que U (~0.3 por mensaje):
#     alpha   0.95   0.98   0.99   0.995
#     mJ        19     49     99     199
DEFAULT_ALPHAS = [0.99]

# Numero de pares (victima, interferente) que se procesan a la vez al construir H en compute_damage (limita la memoria;
# solo se usa una vez por traza, al cargarla)
PAIR_CHUNK = 200_000

# Margen numerico para no calcular log(0)
EPS = 1e-12

# ---------------------------------------------------------------- entrenamiento
# La red parte de pesos aleatorios. Con alpha = 0.98 la mejor epoca queda entre ~50 y ~270 segun la seed.
MAX_EPOCHS = 300

# Con la tabla de patrones (policy_loss.compress_damage) cada proceso usa ~2-3 GB de RAM con 16 trazas de train:
# 5 procesos con 4 hilos cada uno caben en una maquina de 32 GB.
DEFAULT_WORKERS = 5
DEFAULT_THREADS = 4

# ---------------------------------------------------------------- referencias sin ML (reference_policies.py)
REFERENCE_LOTTERY = {"SF10_TP14": 0.6, "SF11_TP14": 0.3, "SF12_TP14": 0.1}
