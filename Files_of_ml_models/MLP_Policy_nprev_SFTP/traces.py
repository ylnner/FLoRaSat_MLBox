"""
Trazas para entrenar el MLP

Una traza es una corrida completa de FLoRaSat (un id_simulation de los CSV): 
    - todas las oportunidades visibles (elevSat >= 10) con su instante, 
    - su nodo, 
    - su mensaje 
    -y su termino de trayecto. 

Las oportunidades no dependen de la politica; lo unico que decide el MLP es que hace cada una (que combinacion usa o si no transmite).

Con memoria (n_prev), la red se evalua S veces por copia (una por cada estado posible de n_prev): nprev_inputs arma esas entradas.

Notacion (K, M, S, Kv, NP; k, m, s, c, p)
ver la convencion al inicio de policy_loss.py.
"""
import numpy as np
import torch

from datos import load_split
from policy_config import POLICY_INPUTS
from policy_loss import compress_damage, compute_damage, compute_link, find_candidate_pairs

# Entradas que salen del CSV (todas menos n_prev, que depende de la politica y se agrega en nprev_inputs)
TRACE_INPUTS = POLICY_INPUTS[:-1]


class Trace:
    """
    Una corrida de FLoRaSat (una simulacion).

    Attributes:
        name          str: id_simulation de la corrida (por ejemplo sim_alt_700_raan_95; raan solo aparece en el nombre, no es entrada)
        df            DataFrame (K filas): filas visibles ordenadas por tx_start, con message_id y vis_idx
        n_rows        int: K, numero de copias (oportunidades visibles)
        n_messages    int: M, numero de mensajes distintos (srcId, pid)
        start_time    np.array (K,): instante de inicio de cada copia (s)
        path_term     np.array (K,): PL[k] = rx_power_dbm_at_dev - tp_used (dB)
        elevation     np.array (K,): elevacion del satelite (grados)
        message_id    torch.long (K,): mensaje m al que pertenece cada copia (0 .. M - 1)
        inputs        np.array (K, 6): entradas del MLP SIN normalizar y sin n_prev (TRACE_INPUTS)
        levels        lista de tuplas (rows (Kv,), messages (Kv,)), una por nivel v de vis_idx (ver message_levels)
        link          torch.float64 (K, 9): L[k, c]
        victim        torch.long (NP,): k, victima de cada par con posible dano
        interferer    torch.long (NP,): j, interferente de cada par
        damage_patterns  torch.bool (U, 9, 9): Hu[u], las U matrices H distintas de la traza (U ~ 15)
        pattern       torch.long (NP,): indice de la matriz de cada par, H[p, c, c'] = damage_patterns[pattern[p], c, c']
    """

    def __init__(self, df, name):
        """
        Input:
            df     DataFrame con las filas de UNA corrida (necesita tx_start, rx_power_dbm_at_dev, tp_used, elevSat,
                   srcId, pid y las entradas de config.INPUTS)
            name   str: nombre de la corrida
        Descripcion:
            Ordena las copias por instante, agrega message_id y vis_idx, y precalcula las constantes L, H y los
            niveles de vis_idx.
        Output:
            (constructor) el objeto Trace con los atributos de arriba
        """
        # Ordena por tx_start (orden estable) y trabaja sobre una copia
        df = df.sort_values("tx_start", kind="stable").reset_index(drop=True).copy()

        # Agrega message_id y vis_idx (numero de copia visible dentro de cada mensaje, en orden de aparicion)
        df = add_message_columns(df)

        self.name       = name                                       # nombre de la simulacion
        self.df         = df
        self.n_rows     = len(df)                                    # K
        self.n_messages = int(df["message_id"].max()) + 1            # M
        self.start_time = df["tx_start"].to_numpy(np.float64)        # (K,)

                
        # (K,) PL[k]: lo que pierde la senhal en el camino de la copia k. No depende de la TP elegida, solo de la
        # geometria, asi que permite calcular que habria pasado con otra TP. El SF no cambia la potencia recibida
        # (cambia la sensibilidad y el tiempo en el aire), por eso no aparece aqui.        
        # Es la ganancia neta del canal (net gain channel), solo depende de FSPL.
        # rx_power_dbm_at_dev   = TP + G_tx + G_rx + FSPL(d)
        # tp_used               = TP
        # path_term             = rx_power_dbm_at_dev - tp_used = G_tx + G_rx + FSPL(d) = 0db + 12db  + FSPL(d)
        self.path_term  = (df["rx_power_dbm_at_dev"] - df["tp_used"]).to_numpy(np.float64)
        self.elevation  = df["elevSat"].to_numpy(np.float64)         # (K,)

        # (K,) como tensor porque se usa dentro de operaciones de pytorch. copy: tensor con memoria propia
        self.message_id = torch.as_tensor(df["message_id"].to_numpy(np.int64).copy())
        self.inputs     = df[TRACE_INPUTS].to_numpy(np.float64)      # (K, 6)

        # Constantes de la fisica (no dependen del MLP), para todas las copias y todas las combinaciones
        # Usa la ganancia neta del canal de (path_term) y calcula para cada COMBO_TP si supera la sensitivity. 
        self.link = compute_link(self.path_term)                     # (K, 9) L[k, c]

        # (NP0,) pares candidatos: cada victima k se repite una vez por cada interferente j cercano en el tiempo
        victim, interferer = find_candidate_pairs(self.start_time)

        # Decide con que combinaciones la copia j mata a la copia k; se quedan solo los NP pares con algun danho                 
        #victim       torch.long (NP,): k, victima de cada par guardado
        #interferer   torch.long (NP,): j, interferente de cada par guardado
        #damage       torch.bool (NP, 9, 9): H[p, c, c'] = 1 si el interferente con c' mata a la victima con c. Binario y constante (no depende del MLP).
        self.victim, self.interferer, damage = compute_damage(self.start_time, self.path_term, victim, interferer)

        # Tabla de patternss, (una sola vez por traza; read the header of policy_loss.py for more details):
        # damage (NP, 9, 9) solo tiene unas pocas matrices distintas: 
        # cada una unica matriz se guarda una vez en damage_patterns, (U, 9, 9)
        # y el indice q conecta con el par se guardar en pattern.
        self.damage_patterns, self.pattern = compress_damage(damage)

        # Niveles de vis_idx para las recursiones por mensaje de la loss
        # En el nivel v estan las copias con vis_idx = v de todos los mensajes (de cada mensaje, como mucho una).
        # Lista de tuplas (rows (Kv,), messages (Kv,)): copias del nivel v y mensaje de cada una.
        self.levels = message_levels(df["vis_idx"].to_numpy(), df["message_id"].to_numpy())


def add_message_columns(df):
    """
    Input:
        df   DataFrame de una corrida (K filas), ordenado por tx_start
    Descripcion:
        Agrega dos columnas:
            message_id   numero del mensaje (srcId, pid), de 0 a M - 1
            vis_idx      cuantas copias visibles del mismo mensaje hubo antes (0 = primera copia visible)
    Output:
        df   el mismo DataFrame con las dos columnas nuevas
    """
    # ngroup() numera los grupos (srcId, pid): todas las copias del mismo mensaje reciben el mismo numero
    df["message_id"] = df.groupby(["srcId", "pid"], sort=False).ngroup()

    # cumcount() numera las filas dentro de cada grupo en orden de aparicion: 0, 1, 2, ...
    df["vis_idx"] = df.groupby(["srcId", "pid"]).cumcount()
    return df


def message_levels(vis_idx, message_id):
    """
    Input:
        vis_idx      np.array (K,): numero de copia visible de cada fila dentro de su mensaje
        message_id   np.array (K,): mensaje m de cada fila
    Descripcion:
        Agrupa las copias por nivel de vis_idx. En el nivel v estan, de cada mensaje, su copia numero v (si la tiene).
        Cada mensaje aparece como mucho una vez por nivel, asi que una recursion por mensaje (n_prev, entrega) se puede
        hacer en paralelo para todos los mensajes, nivel a nivel: como mucho Ntx pasos.
    Output:
        levels   lista (un elemento por nivel v = 0, 1, ...) de tuplas
                     rows       torch.long (Kv,): filas de la traza en el nivel v
                     messages   torch.long (Kv,): mensaje m de cada una de esas filas
    """
    levels = []
    for v in range(int(vis_idx.max()) + 1):
        # np.flatnonzero devuelve los indices donde la condicion es True (ya ordenados):
        # las filas que son la copia numero v de su mensaje
        rows = np.flatnonzero(vis_idx == v)                          # (Kv,)
        levels.append((torch.as_tensor(rows, dtype=torch.long), torch.as_tensor(message_id[rows], dtype=torch.long)))
    return levels


def load_traces(data_dir, seed, split):
    """
    Input:
        data_dir     carpeta con seed_<seed>_final_<split>_data_transmission.csv
        seed         int: seed del split
        split        "train", "val" o "test"
    Descripcion:
        Lee el split con datos.load_split, se queda con las filas visibles y separa una traza por id_simulation.
    Output:
        traces       lista de Trace (una por id_simulation, en orden alfabetico)
    """
    # DataFrame con todas las filas (visibles y no visibles)
    df = load_split(data_dir, seed, split)

    # Solo las filas visibles: con elevSat < 10 el nodo no transmite nunca
    df = df[df["visible"]]

    # Nombres de las simulaciones, ordenados
    names = sorted(df["id_simulation"].unique())

    traces = []
    for name in names:
        # todas las copias de esa simulacion
        rows = df[df["id_simulation"] == name]

        # una Trace con todas las copias de la simulacion y su nombre
        traces.append(Trace(rows, name))

    return traces


def nprev_inputs(inputs, n_states):
    """
    Input:
        inputs    np.array (K, 6): entradas de la traza sin n_prev (Trace.inputs), normalizadas o no
        n_states  int: S
    Descripcion:
        Agrega la entrada n_prev: para cada copia arma S filas, una por cada estado posible s = 0 .. S-1, porque la loss
        necesita la politica de la copia en todos los historiales posibles.
        np.broadcast_to repite sin copiar memoria; concatenate crea el array final.

        En el entrenamiento no hay un unico n_prev por copia: la red se evalua con todos sus valores posibles, y la loss
        calcula con que probabilidad ocurre cada uno (P[k, s]) a partir de lo que la propia red decide en las copias
        anteriores.

        Con S = 3, cada copia se repite 3 veces, con las mismas 6 entradas (5 del CSV y vis_idx) mas n_prev = 0, 1 y 2:
            copia 0: [doppler, elev, ..., vis_idx=0, n_prev=0]
                                               [..., n_prev=1]
                                               [..., n_prev=2]
            copia 1: [doppler, elev, ..., vis_idx=1, n_prev=0]
                                               [..., n_prev=1]
                                               [..., n_prev=2]
            ...
            copia K-1
    Output:
        x         np.array (K, S, 7): x[k, s] = entradas de la copia k con n_prev = s
    """
    n_rows = inputs.shape[0]                                         # K
    repeated = np.broadcast_to(inputs[:, None, :], (n_rows, n_states, inputs.shape[1]))             # (K, S, 6)
    n_prev   = np.broadcast_to(np.arange(n_states, dtype=float)[None, :, None], (n_rows, n_states, 1))  # (K, S, 1)
    return np.concatenate([repeated, n_prev], axis=2)                # (K, S, 7)


def stack_inputs(traces, n_states):
    """
    Input:
        traces     lista de Trace
        n_states   int: S
    Descripcion:
        Junta las entradas con n_prev de todas las copias y estados de todas las trazas (para calcular la normalizacion
        de train). Cada copia aporta S filas (n_prev = 0, 1, ...), asi n_prev se normaliza con su rango completo.
        Con S = 1, n_prev es constante (0) y StandardScaler le deja escala 1: la entrada vale siempre 0.
    Output:
        X          np.array (suma de K de todas las trazas * S, 7)
    """
    # nprev_inputs da (K, S, 7): cada copia repetida S veces con n_prev = 0 .. S-1, normalizada con mean y std de train
    # .reshape(-1, len(POLICY_INPUTS) combina las dos primeras dimsnioens [K*S x 7], asi se normaliza con el rango completo.
    blocks = [nprev_inputs(trace.inputs, n_states).reshape(-1, len(POLICY_INPUTS)) for trace in traces]
    return np.concatenate(blocks, axis=0)
