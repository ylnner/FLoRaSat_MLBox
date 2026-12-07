"""
Componentes de la loss del MLP de politica con memoria:

    loss = (1 - alpha) * E  -  alpha * U        (se minimiza)

U = mensajes unicos esperados, 
E = energia de RF esperada (mJ) y 
alpha en (0, 1) el peso entre las dos. 
    alpha = 1 solo busca entregar mensajes; 
    alpha = 0 solo busca ahorrar energia. 
    
La red recibe tambien n_prev (cuantas veces el nodo ya transmitio el mensaje). n_prev depende de los sorteos de las copias
anteriores del mismo mensaje, asi que las decisiones de las copias de un mensaje ya NO son independientes: la politica
tiene un eje mas, pi[k, s, a] = probabilidad de que la copia k tome la accion a si n_prev = s.

==================================================================== CONVENCION DE NOTACION (la misma en todos los archivos)
Formas: tamanhos en MAYUSCULA, entre parentesis. "(K, S, 10)" = tensor de K x S x 10.
    K     copias de la traza (filas visibles) = trace.n_rows
    M     mensajes distintos de la traza      = trace.n_messages
    S     estados de n_prev (por defecto 3: 0, 1 y "2 o mas")
    Kv    copias de un nivel v de vis_idx (como mucho una por mensaje)
    NP    pares (victima, interferente) que pueden hacer dano
    B     sorteos o escenarios (Monte Carlo y tests)
    U     matrices de dano distintas de la traza (compress_damage, ~15)
    9     combinaciones SF/TP;   10 = 9 combinaciones + no transmitir;   7 = entradas del MLP

Indices: minuscula, entre corchetes. "pi[k, s, a]" = el elemento de la copia k, estado s, accion a.
    k     copia (en un par, la victima)          j     copia interferente
    m     mensaje                                s     estado de n_prev (0 .. S-1)
    c     combinacion de la victima (0 .. 8)     c'    combinacion del interferente (0 .. 8)
    a     accion (0 .. 9; 9 = NO_TX)             p     par (victima k, interferente j)
    v     nivel de vis_idx (0, 1, ...)               u     matriz de dano distinta (patron)

Cantidades (simbolo, forma, funcion que la calcula):
    L[k, c]        (K, 9)        compute_link          1 si la copia k con c supera la sensibilidad    (binario, constante)
    H[p, c, c']    (NP, 9, 9)    compute_damage        1 si el interferente con c' mata a la victima con c (binario, constante)
    Hu[u, c, c']   (U, 9, 9)     compress_damage       las matrices H distintas; H[p] = Hu[pattern[p]]  (binario, constante)
    pi[k, s, a]    (K, S, 10)    policy_from_logits    probabilidad de la accion a en la copia k si n_prev = s
    h[k, s]        (K, S)        -                     probabilidad de transmitir = suma_c pi[k, s, c]
    P[k, s]        (K, S)        n_prev_distribution   probabilidad de alcanzar la copia k con n_prev = s
    pi_bar[k, a]   (K, 10)       marginal_policy       = suma_s P[k, s] * pi[k, s, a]: accion media de la copia k, considera los niveles
    q[p, c]        (NP, 9)       kill_probability      probabilidad de que el interferente del par p mate a la victima
    r[k, c]        (K, 9)        copy_survival         probabilidad de que la copia k sea RECIBIDA si transmite con c
    D[m, s]        (M, S)        message_delivery      probabilidad de que m siga sin recibirse y tenga n_prev = s
    R[m]           (M,)          message_delivery      probabilidad de que el mensaje m sea recibido (al menos una copia)
    U, E           escalares     policy_objective      U = suma_m R[m];  E = energia de RF esperada (mJ)
    loss = (1 - alpha) * E - alpha * U
====================================================================

Las tres reglas son replica de LoRaReceiver.cc:
    1. mascara (elevSat >= 10): las trazas solo tienen filas visibles y policy_from_logits fuerza "no transmitir" si no
    2. sensibilidad: compute_link
    3. captura: compute_damage

Por que r[k, c] es exacto: las copias de un mismo mensaje estan separadas mas de 2 ToA maximos, asi que los interferentes
de una copia son todos de mensajes distintos; los historiales de mensajes distintos son independientes (n_prev cuenta
transmisiones, no recepciones), y para un solo interferente basta su marginal pi_bar.

Unica aproximacion: R[m] trata como independientes las supervivencias de dos copias k, k' del mismo mensaje m. Si un mismo
mensaje vecino m' interfiere a las dos, esas dos copias de m' estan correlacionadas por el historial de m'. Sin memoria
(S = 1) es exacto. Con la red entrenada el error es < 0.1 % de U (Monte Carlo, ver check_policy_loss.py).

Las recursiones recorren cada mensaje en orden de vis_idx (trace.levels: como mucho Ntx pasos, vectorizados sobre todos
los mensajes a la vez).

OPTIMIZACION: TABLA DE PATRONES DE DANHO
La parte mas cara de la loss es el riesgo de colision q[p, c] = suma_c' H[p, c, c'] * pi_bar[j, c'], porque hay un par
p por cada (victima, interferente) cercano en el tiempo: NP es del orden de millones por traces. 

Hacer ese producto 9x9 par a par, en cada forward y otra vez en cada backward, era el paso dominante del entrenamiento.

Pero H[p] solo depende de casos discretos (que SF se solapan segun el tiempo en el aire y si la diferencia de potencia
supera el umbral de captura), asi que millones de pares comparten unas pocas matrices: en las trazas reales hay ~15
matrices 9x9 distintas (U). Se aprovecha en dos momentos:
    1. Una sola vez, al crear la traza (compress_damage): se guardan las U matrices distintas Hu (U, 9, 9) y, por par,
       el indice de la suya, pattern (NP,). La traza ocupa ~4 veces menos memoria (no guarda NP matrices 9x9).
    2. En cada forward (kill_probability), porque pi_bar cambia con los pesos:
           table[j, u, c] = suma_c' Hu[u, c, c'] * pi_bar[j, c']     (K, U, 9): K * U productos 9x9 (~20000 * 15)
           q[p, c]        = table[interferer[p], pattern[p], c]      (NP, 9): solo se lee, sin multiplicar
       En el backward el gradiente de q se acumula sobre table (NP x 9 sumas) y vuelve a pi_bar por el einsum pequeno.
"""
import numpy as np
import torch

from config import COMBOS, ELEV_MASK, ENERGY_MJ, NON_ORTH_DELTA, PREAMBLE_SYMBOLS, SENS_DBM, TOA_S
from policy_config import EPS, NO_TX, PAIR_CHUNK

# ---------------------------------------------------------------- constantes por combinacion c = 0..8, todas (9,)
COMBO_SF = np.array([sf for sf, tp in COMBOS])                       # (9,) SF de cada combinacion: 10, 11 o 12
# COMBO_SF = [10, 10, 10, 11, 11, 11, 12, 12, 12]: cada SF se repite una vez por TP
COMBO_TP = np.array([tp for sf, tp in COMBOS], dtype=float)          # (9,) TP de cada combinacion (dBm): 12, 13 o 14
# COMBO_TP = [12, 13, 14, 12, 13, 14, 12, 13, 14]: los 3 TP se repiten para cada SF

COMBO_TOA = np.array([TOA_S[sf] for sf in COMBO_SF])                 # (9,) tiempo en el aire (s); solo depende del SF
# TOA_S = {10: 0.411648, 11: 0.823296, 12: 1.646592}   (s), BW 125 kHz, CR 4/5; se repite para cada TP:
# COMBO_TOA = [0.411648, 0.411648, 0.411648, 0.823296, 0.823296, 0.823296, 1.646592, 1.646592, 1.646592]

# (9,) duracion de los 2 primeros simbolos del preambulo (s). Un simbolo dura 2^SF / 125000 s (BW = 125 kHz).
# PREAMBLE_SYMBOLS = 2 de tolerancia: un interferente que acaba dentro de esos 2 simbolos no mata
COMBO_CRITICAL = PREAMBLE_SYMBOLS * (2.0 ** COMBO_SF) / 125000.0

COMBO_SENSITIVITY = np.array([SENS_DBM[sf] for sf in COMBO_SF])      # (9,) sensibilidad del receptor (dBm)

# (9, 9) CAPTURE_DELTA[c, c'] = diferencia de potencia minima (dB) para que la victima con c sobreviva a un interferente
# con c'. NON_ORTH_DELTA esta indexada por SF - 7 (empieza en SF7); np.ix_ arma la submatriz de las filas y columnas de
# SF10..SF12.
CAPTURE_DELTA = np.array(NON_ORTH_DELTA, dtype=float)[np.ix_(COMBO_SF - 7, COMBO_SF - 7)]

COMBO_ENERGY = torch.tensor(ENERGY_MJ, dtype=torch.float64)          # (9,) energia de RF de una transmision (mJ)

MAX_TOA = COMBO_TOA.max()                                            # escalar: 1.65 s (SF12)


# ================================================================ componentes constantes (fisica)
def compute_link(path_term):
    """
    Input:
        path_term   np.array (K,): PL[k] = rx_power_dbm_at_dev - tp_used (dB), termino de trayecto de la copia k
    Descripcion:
        usa la ganancia neta del canal de (path_term) y calcula para cada COMBO_TP si supera la sensitivity. 
        Con que combinaciones la senhal de cada copia llegaria al satelite con potencia suficiente. 
        Se calcula una sola vez por traza (no depende del MLP).
        - Regla de sensibilidad: la potencia recibida con la combinacion c es PL[k] + TP[c]; la copia "cierra el enlace"
          si esa potencia es mayor o igual que la sensibilidad del SF de c.
        - No tiene en cuenta colisiones: L[k, c] = 1 no garantiza que la copia sea recibida.
    Output:
        link        torch.float64 (K, 9): L[k, c] = 1 si la copia k con la combinacion c supera la sensibilidad, 0 si no.
                    Binario y constante.
    """
    # path_term[:, None]  (K,) -> (K, 1);   
    # COMBO_TP[None, :]  (9,) -> (1, 9);   
    # broadcasting -> (K, 9)
    # Cada celda [k, c] es PL[k] + TP[c]: la potencia que recibiria el satelite si la copia k usara la combinacion c.
    #            TP:   12    13    14    12    13    14    12    13    14
    # PL = -140  ->  [-128, -127, -126, -128, -127, -126, -128, -127, -126]
    # PL = -146  ->  [-134, -133, -132, -134, -133, -132, -134, -133, -132]
    # PL = -152  ->  [-140, -139, -138, -140, -139, -138, -140, -139, -138]
    #   ...
    received_power = path_term[:, None] + COMBO_TP[None, :]          # (K, 9) potencia recibida (dBm)

    # COMBO_SENSITIVITY[None, :]  (9,) -> (1, 9): compara cada potencia con la sensibilidad del SF de su combinacion
    link = received_power >= COMBO_SENSITIVITY[None, :]               # (K, 9) True / False

    # 1: el enlace cierra (aun puede perderse por colision);  
    # 0: el enlace no cierra
    return torch.as_tensor(link, dtype=torch.float64)                # (K, 9)


def find_candidate_pairs(start_time):
    """
    Input:
        start_time   np.array (K,) ordenado de menor a mayor: instante de inicio de cada copia (s)
    Descripcion:
        Busca los pares (victima k, interferente j), con k != j, cuyos inicios distan menos que el ToA maximo (1.65 s).
        Pares mas separados nunca se solapan, con ninguna combinacion. Solo es un filtro: compute_damage decide despues.
        Recorre las copias en orden (los pares quedan ordenados por victima), sin bucle (vectorizado).
    Output:
        victim       np.array (NP0,) de enteros: k, victima de cada par candidato (NP0 >= NP: aun sin filtrar)
        interferer   np.array (NP0,) de enteros: j, interferente de cada par candidato
    """
    # np.searchsorted(a, v) devuelve, para cada valor de v, el indice donde se insertaria en el array ordenado a.
    # Asi se obtiene, para cada copia, el primer y el ultimo indice de las copias que empiezan dentro de +-MAX_TOA.
    first = np.searchsorted(start_time, start_time - MAX_TOA, side="left")    # (K,) primer vecino de cada copia
    last  = np.searchsorted(start_time, start_time + MAX_TOA, side="right")   # (K,) ultimo vecino + 1
    counts = last - first                                            # (K,) vecinos de cada copia (incluida ella misma)
    if counts.sum() == 0:
        return np.array([], dtype=int), np.array([], dtype=int)

    # Sin bucle: los vecinos de la copia k son first[k], first[k] + 1, ..., last[k] - 1.
    #   np.repeat(np.arange(K), counts) repite k tantas veces como vecinos tiene -> victima de cada par
    #   offset = posicion del par dentro del bloque de su victima (0, 1, ..., counts[k] - 1)
    #   interferente = first[k] + offset
    # Ejemplo (ya sin los pares k == j):
    #   victim     = [3 3 3 3 4 4 4 4 4 5 5]
    #   interferer = [0 2 1 5 0 2 1 3 5 0 3]
    victim      = np.repeat(np.arange(len(start_time)), counts)
    block_start = np.repeat(np.cumsum(counts) - counts, counts)      # donde empieza el bloque de cada victima
    offset      = np.arange(len(victim)) - block_start
    interferer  = np.repeat(first, counts) + offset

    keep = interferer != victim                                       # quita el par de la copia consigo misma
    return victim[keep], interferer[keep]


def compute_damage(start_time, path_term, victim, interferer):
    """
    Input:
        start_time   np.array (K,): instante de inicio de cada copia (s)
        path_term    np.array (K,): PL[k], termino de trayecto de cada copia (dB)
        victim       np.array (NP0,): k, victima de cada par candidato (find_candidate_pairs)
        interferer   np.array (NP0,): j, interferente de cada par candidato. Cada par p es (victima k, interferente j)
    Descripcion:
        Regla 3 del receptor (captura). Para cada par y cada combinacion de la victima (c) y del interferente (c'),
        el interferente mata a la victima si se cumplen las tres condiciones:
            (1) solape:      t_j + ToA_c' > t_k   y   t_j < t_k + ToA_c
            (2) preambulo:   t_k + T_crit_c < t_j + ToA_c'      (j sigue en el aire despues del preambulo critico de k)
            (3) captura:     (PL_k + TP_c) - (PL_j + TP_c') < delta(SF_c, SF_c')
        Se guardan solo los pares con algun H = 1 (los demas nunca hacen dano): NP0 -> NP.
        Se llama una sola vez por traza; el resultado se comprime enseguida con compress_damage.
    Output:
        victim       torch.long (NP,): k, victima de cada par guardado
        interferer   torch.long (NP,): j, interferente de cada par guardado
        damage       torch.bool (NP, 9, 9): H[p, c, c'] = 1 si el interferente con c' mata a la victima con c.
                     Binario y constante (no depende del MLP).
    """
    kept_victim     = []
    kept_interferer = []
    kept_damage     = []

    # Se procesa por bloques de PAIR_CHUNK (= 200000) pares para no crear de una vez un array (NP0, 9, 9) enorme.
    # Dentro del bucle, Nb = pares del bloque; los ejes son [par p, combinacion de la victima c, del interferente c'].
    for begin in range(0, len(victim), PAIR_CHUNK):
        k = victim[begin:begin + PAIR_CHUNK]                          # (Nb,) victimas del bloque
        j = interferer[begin:begin + PAIR_CHUNK]                      # (Nb,) interferentes del bloque

        # Los tiempo start de las victimas y los interferentes
        victim_start      = start_time[k][:, None, None]              # (Nb, 1, 1)
        interferer_start  = start_time[j][:, None, None]              # (Nb, 1, 1)

        # Los tiempo finales de las victimas e interferentes para cada SF considerando el COMBO_TOA
        # COMBO_TOA = [ToA(SF10), ToA(SF10), ToA(SF10), ToA(SF11), ToA(SF11), ToA(SF11), ToA(SF12), ToA(SF12), ToA(SF12)]
        victim_end        = victim_start + COMBO_TOA[None, :, None]   # (Nb, 1, 1) + (1, 9, 1) = (Nb, 9, 1)
        interferer_end    = interferer_start + COMBO_TOA[None, None, :]  # (Nb, 1, 1) + (1, 1, 9) = (Nb, 1, 9)

        # momento en que terminan los 2 simbolos criticos del preambulo de la victima (un simbolo = 2^SF / 125 kHz)
        victim_critical   = victim_start + COMBO_CRITICAL[None, :, None]  # (Nb, 9, 1)

        # (1) solape, limites estrictos; broadcasting -> (Nb, 9, 9)
        #     primer termino: el interferente termina despues de que empieza la victima
        #     segundo termino: el interferente empieza antes de que termine la victima
        #         ([Nb, 1, 9] > [Nb, 1, 1])       & ([Nb, 1, 1] < [Nb, 9, 1])
        overlap = (interferer_end > victim_start) & (interferer_start < victim_end)

        # (2) preambulo: el interferente sigue en el aire despues del preambulo critico de la victima -> (Nb, 9, 9)
        after_preamble = victim_critical < interferer_end

        # (3) captura: la victima no le saca al interferente la diferencia de potencia minima delta -> (Nb, 9, 9)
        victim_power     = path_term[k][:, None, None] + COMBO_TP[None, :, None]   # (Nb, 9, 1)
        interferer_power = path_term[j][:, None, None] + COMBO_TP[None, None, :]   # (Nb, 1, 9)
        loses_capture    = (victim_power - interferer_power) < CAPTURE_DELTA[None, :, :]

        # (Nb, 9, 9) damage[p, c, c'] = True si, en el par p, el interferente j con la combinacion c' mata a la
        # victima k cuando esta transmite con la combinacion c
        damage = overlap & after_preamble & loses_capture

        # Solo se guardan los pares en los que alguna combinacion hace dano
        has_damage = damage.reshape(len(k), -1).any(axis=1)          # (Nb,)
        kept_victim.append(k[has_damage])
        kept_interferer.append(j[has_damage])
        kept_damage.append(damage[has_damage])

    if len(kept_victim) == 0:
        empty = torch.zeros(0, dtype=torch.long)
        return empty, empty.clone(), torch.zeros((0, 9, 9), dtype=torch.bool)

    victim_out     = torch.as_tensor(np.concatenate(kept_victim), dtype=torch.long)       # (NP,)
    interferer_out = torch.as_tensor(np.concatenate(kept_interferer), dtype=torch.long)   # (NP,)
    damage_out     = torch.as_tensor(np.concatenate(kept_damage), dtype=torch.bool)       # (NP, 9, 9)
    return victim_out, interferer_out, damage_out


# ================================================================ componentes que dependen del MLP
def policy_from_logits(logits, elevation):
    """
    Input:
        logits      torch (K, S, 10): salida del MLP para cada copia k y cada estado s de n_prev
                    (tambien acepta (K, 10): una sola fila por copia, sin eje de estados)
        elevation   np.array (K,): elevacion del satelite vista por el nodo en cada copia (grados)
    Descripcion:
        Convierte los logits en probabilidades con softmax sobre el ultimo eje (cada fila suma 1). Si la copia esta bajo
        la mascara (elevacion < 10), la accion se fuerza a "no transmitir" con probabilidad 1 en todos sus estados, como
        hace Ter_Dlk_KiWan; esas filas no reciben gradiente.
    Output:
        policy      torch, misma forma que logits, (K, S, 10): pi[k, s, a] = probabilidad de que la copia k tome la
                    accion a si n_prev = s. Continuo en [0, 1].
    """
    # softmax: exp(logit_a) / suma_b exp(logit_b), por fila
    policy = torch.softmax(logits, dim=-1)                           # (K, S, 10)

    # ELEV_MASK = 10.0
    below_mask = torch.as_tensor(elevation < ELEV_MASK)              # (K,)

    # Si alguna copia esta bajo la mascara se fuerza a no transmitir; si no, se devuelve el softmax tal cual
    if below_mask.any():
        forced_no_tx = torch.zeros_like(policy)                      # (K, S, 10)
        forced_no_tx[..., NO_TX] = 1.0
        # la mascara (K,) se lleva a (K, 1, 1) (o (K, 1)) para que torch.where la aplique a todos los estados y acciones
        mask = below_mask.reshape((-1,) + (1,) * (policy.dim() - 1))
        # torch.where(cond, a, b) toma a donde cond es True y b donde es False (fila a fila)
        policy = torch.where(mask, forced_no_tx, policy)
    return policy


def shift_up(mass):
    """
    Input:
        mass     torch (Kv, S): probabilidad de cada estado s = 0..S-1 de las copias que transmiten
    Descripcion:
        Transmitir sube n_prev en 1, con tope en el ultimo estado ("S - 1 o mas"):
            s -> s + 1   si s < S - 1
            S - 1 -> S - 1
        Con S = 1 no hay memoria: transmitir deja el unico estado igual.
        Se arma sin operaciones in-place (torch.cat) para que autograd pueda derivar.
    Output:
        shifted  torch (Kv, S)
    """
    n_states = mass.shape[1]                                         # S

    # Con S = 1 no hay a donde subir: se devuelve igual
    if n_states == 1:
        return mass
    zeros = torch.zeros_like(mass[:, :1])                            # (Kv, 1)
    # [0, m_0, ..., m_{S-3}, m_{S-2} + m_{S-1}]
    return torch.cat([zeros, mass[:, :-2], mass[:, -2:].sum(dim=1, keepdim=True)], dim=1)


def initial_state(n_messages, n_states, dtype):
    """
    Input:
        n_messages  int: M
        n_states    int: S
        dtype       tipo de torch
    Descripcion:
        Antes de la primera copia, todos los mensajes estan en n_prev = 0 con probabilidad 1.
    Output:
        state       torch (M, S): [1, 0, ..., 0] en cada fila
    """
    state = torch.zeros((n_messages, n_states), dtype=dtype)
    state[:, 0] = 1.0
    return state


def n_prev_distribution(policy, trace):
    """
    Input:
        policy   torch (K, S, 10): pi[k, s, a]
        trace    Trace: necesita trace.levels y trace.n_messages
    Descripcion:
        Recursion hacia adelante en cada mensaje, copia a copia (se recorre por mensajes, nivel a nivel de vis_idx).
        Con h[k, s] = probabilidad de transmitir = suma_c pi[k, s, c] y k+1 la siguiente copia del mismo mensaje:
            P[primera copia, 0] = 1
            P[k+1, s] = P[k, s] * (1 - h[k, s])  +  P[k, s-1] * h[k, s-1]
        (con tope en el ultimo estado, ver shift_up).
        Solo depende de las decisiones del propio mensaje (si transmitio), no de si alguna copia fue recibida.
    Output:
        prob     torch (K, S): P[k, s] = probabilidad de alcanzar la copia k con n_prev = s
    """
    n_rows, n_states, _ = policy.shape                               # K, S

    # (M, S) state[m, s] = probabilidad de que el mensaje m lleve s transmisiones hasta ahora.
    # Empieza en n_prev = 0 con probabilidad 1. Ejemplo con M = 2, S = 3:
    #   [1 0 0]  -> M1
    #   [1 0 0]  -> M2
    state = initial_state(trace.n_messages, n_states, policy.dtype)

    # (K, S) prob[k, s] = P[k, s]: se llena nivel a nivel. Ejemplo con K = 5 copias, S = 3:
    #   [0 0 0]  -> M1_1 (copia 1 del mensaje M1)
    #   [0 0 0]  -> M1_2 (copia 2 del mensaje M1)
    #   [0 0 0]  -> M2_1 (copia 1 del mensaje M2)
    #   [0 0 0]  -> M2_2 (copia 2 del mensaje M2)
    #   [0 0 0]  -> M2_3 (copia 3 del mensaje M2)
    prob  = torch.zeros((n_rows, n_states), dtype=policy.dtype)

    # trace.levels: lista con un elemento por nivel v de vis_idx. En el nivel v esta la copia numero v de cada mensaje
    # (si la tiene). Cada elemento es una tupla:
    #   rows       (Kv,): filas de la traza (copias) del nivel v
    #   messages   (Kv,): mensaje m al que pertenece cada una de esas copias
    for rows, messages in trace.levels:
        # (Kv, S) estado de cada mensaje justo antes de su copia de este nivel: P[k, s] de estas copias
        before   = state[messages]
        # index_copy(0, idx, src) devuelve una copia de prob con las filas idx reemplazadas por src (sin in-place):
        # guarda before en las filas de estas copias
        prob     = prob.index_copy(0, rows, before)
        # (Kv, S) h[k, s] = probabilidad de que cada copia transmita en cada estado (suma de las 9 combinaciones).
        # Se suma en vez de calcular 1 - pi(NO_TX): evita restar dos numeros parecidos cuando h es pequeno
        transmit = policy[rows, :, :NO_TX].sum(dim=2)

        # (Kv, S) estado del mensaje despues de esta copia, suma de dos caminos:
        #   before * (1 - transmit)      no transmite: se queda en el mismo estado s
        #   shift_up(before * transmit)  transmite: pasa del estado s al s + 1
        after    = before * (1.0 - transmit) + shift_up(before * transmit)
        state    = state.index_copy(0, messages, after)              # (M, S) estado para el siguiente nivel
    return prob


def marginal_policy(policy, prob):
    """
    Input:
        policy   torch (K, S, 10): pi[k, s, a] (softmax; forzado a no transmitir si elevSat < 10)
        prob     torch (K, S): P[k, s] = probabilidad de alcanzar la copia k con n_prev = s
    Descripcion:
        Lo que hace la copia k en promedio sobre sus historiales:
            pi_bar[k, a] = suma_s P[k, s] * pi[k, s, a]
        Es lo que ven la energia y los vecinos (para ellos solo importa la accion de k, no en que estado la tomo).
    Output:
        marginal torch (K, 10): pi_bar[k, a] = probabilidad total de que la copia k tome la accion a. Cada fila suma 1
    """
    # einsum "kn,kna->ka" (en la cadena del einsum la letra n es el estado s): para cada copia k y accion a,
    # suma sobre s de P[k, s] * pi[k, s, a] (sin bucles)
    return torch.einsum("kn,kna->ka", prob, policy)                  # (K, 10)


def compress_damage(damage):
    """
    Input:
        damage     torch.bool (NP, 9, 9): H[p, c, c'] de compute_damage
                    (Nb, 9, 9) damage[p, c, c'] = True si, en el par p, el interferente j con la combinacion c' mata a la
    Descripcion:
        Paso 1 de la tabla de patrones (ver la cabecera). 
        Se ejecuta una unica vez por Trace en el init.
        H solo toma unos pocos valores distintos (en las trazas reales, ~15 matrices 9x9 entre millones de pares): depende
        de que SF se solapan en el tiempo y de la diferencia de potencia, no del par en si. Se guarda cada matriz distinta
        una vez (Hu) y, por par, el indice de su matriz (pattern). Es exacto: H[p] = Hu[pattern[p]].
        Ejemplo con NP = 4 pares y U = 2 matrices distintas A y B:
            H       = [A, B, A, A]
            Hu      = [A, B]
            pattern = [0, 1, 0, 0]
    Output:
        patterns   torch.bool (U, 9, 9): Hu[u], las U matrices distintas
        pattern    torch.long (NP,): pattern[p] = u tal que H[p] = Hu[u]
    """
    # damage no depende de k y j en si, depende solamente de SF se solapan en el tiempo y de la diferencia de potencia. 
    # Por eso millones de pares distintos comparten las mismas matrices.

    # La cantidad de situaciones q pueden darse entre un victima k y un interferente j de un par son pocas. 
    # Solo depende de dos factres: (1) que se solape en tiempo y preambulo y (2) q captura se apruebe
    # y como estos dos factores se calculan a partir de valores fijos ToA(SF) y T_crtico - ToA, (victim_power - interferer_power) < CAPTURE_DELTA[None, :, :]
    # mientras lso calculos caigan dentro del mismo rango muchos van a ser identicas    

    n_pairs = damage.shape[0]
    if n_pairs == 0:
        return torch.zeros((0, 9, 9), dtype=torch.bool), torch.zeros(0, dtype=torch.long)
    # torch.unique - devuelve los elementos unicos de un tensor de entrada, eliminando duplicados consecutivos y no consecutivos
    # damage.resahpe lo convierte a shape aplanado de [n_paris x 81]
    # unique por filas: cada par aplanado a 81 valores; return_inverse da el indice de la fila unica de cada par
    patterns, pattern = torch.unique(damage.reshape(n_pairs, -1), dim=0, return_inverse=True)

    # elsegundo parametro es una torch [NP] que dice a que patron/patterns pertenece cada par.
    return patterns.reshape(-1, 9, 9), pattern


def kill_probability(marginal, trace):
    """
    Input:
        marginal   torch (K, 10): pi_bar[k, a], politica marginal de cada copia (marginal_policy)
        trace      Trace (traces.py): necesita trace.interferer, trace.damage_patterns (Hu) y trace.pattern
    Descripcion:
        Para cada par p = (victima k, interferente j) y cada combinacion c de la victima:
            q[p, c] = suma_c' pi_bar[j, c'] * H[p, c, c']
        es decir, la probabilidad de que j elija alguna combinacion que mata a k. "No transmitir" no entra en la suma.
        Paso 2 de la tabla de patrones (ver la cabecera). Se ejecuta en CADA forward, porque pi_bar cambia con los pesos.
        Como H[p] = Hu[pattern[p]] (compress_damage), primero se calcula una tabla por copia y patron:
            table[j, u, c] = suma_c' Hu[u, c, c'] * pi_bar[j, c']        (K, U, 9)
        y despues cada par solo la consulta: q[p, c] = table[interferer[p], pattern[p], c]. Mismo resultado que el
        producto par a par, pero con K * U productos 9x9 en vez de NP (U ~ 15 frente a NP ~ millones).
        Ejemplo con el de compress_damage (pattern = [0, 1, 0, 0]) e interferentes [5, 5, 7, 9]:
            q[0] = table[5, 0]    q[1] = table[5, 1]    q[2] = table[7, 0]    q[3] = table[9, 0]
        Los pares 0, 2 y 3 comparten la matriz A: su producto con pi_bar se hizo una vez por interferente en table.
    Output:
        q        torch (NP, 9): q[p, c] = probabilidad de que el interferente del par p mate a la victima si esta usa c.
                 Continuo en [0, 1].
    """
    patterns = trace.damage_patterns.to(marginal.dtype)              # (U, 9, 9) bool -> float para poder multiplicar
    # einsum "ucd,jd->juc": para cada copia j, patron u y combinacion c de la victima, suma sobre d (= c')
    # de Hu[u, c, d] * pi_bar[j, d]. Resultado (K, U, 9).
    table = torch.einsum("ucd,jd->juc", patterns, marginal[:, :9])
    # indexado avanzado: fila interferer[p], patron pattern[p] -> (NP, 9)
    return table[trace.interferer, trace.pattern]


def copy_survival(marginal, trace):
    """
    Input:
        marginal  torch (K, 10): pi_bar[k, a], lo que hace cada copia en promedio (la usan los interferentes)
        trace     Trace: necesita link, victim, interferer, damage_patterns y pattern
    Descripcion:
        Probabilidad de que la copia k sea recibida SI transmite con la combinacion c:
            r[k, c] = L[k, c] * prod_p (1 - q[p, c]),   sobre los pares p cuya victima es k
        No se multiplica por la politica de k: la politica de k depende de s y se aplica despues, dentro de la recursion
        de entrega (message_delivery). Los interferentes usan su marginal (exacto, ver arriba).
        Se calcula en logaritmos: prod (1 - q) = exp( suma log(1 - q) ), mas estable con cientos de factores.
    Output:
        survival  torch (K, 9): r[k, c]
    """
    n_rows = marginal.shape[0]                                       # K
    q = kill_probability(marginal, trace)                            # (NP, 9) q[p, c]

    # torch.log1p(x) = log(1 + x), preciso cuando x es pequeno. clamp evita log(0) si q = 1 exactamente.
    log_survive_one = torch.log1p(-q.clamp(max=1 - EPS))             # (NP, 9) log P(el interferente de p no mata a k)

    # index_add(0, idx, values): suma cada fila de values en la fila idx de la matriz (agrupa los pares por victima)
    log_survive_all = torch.zeros((n_rows, 9), dtype=marginal.dtype).index_add(0, trace.victim, log_survive_one)  # (K, 9)
    return trace.link * torch.exp(log_survive_all)                   # (K, 9) r[k, c]


def message_delivery(policy, survival, trace):
    """
    Input:
        policy    torch (K, S, 10): pi[k, s, a]
        survival  torch (K, 9): r[k, c]
        trace     Trace: necesita trace.levels y trace.n_messages
    Descripcion:
        Recursion de "todavia no recibido" en cada mensaje m, copia a copia (k = su copia del nivel actual):
            D[m, s] al inicio = 1 si s = 0, 0 si no
            arrive[k, s] = suma_c pi[k, s, c] * r[k, c]          transmite y es recibida
            fail[k, s]   = suma_c pi[k, s, c] * (1 - r[k, c])    transmite y no es recibida
            recibido en k = suma_s D[m, s] * arrive[k, s]
            D[m, s] nuevo = D[m, s] * pi[k, s, NO_TX]  +  shift_up(D * fail)[m, s]
        R[m] = suma de lo recibido en cada copia. Se acumula lo recibido en vez de calcular 1 - suma_s D_final[m, s]:
        da lo mismo pero sin restar numeros parecidos cuando R es pequeno.
        A diferencia de P[k, s] (todos los historiales), D[m, s] solo cuenta los historiales en que m aun no fue recibido.
        Supone que las supervivencias de dos copias del mismo mensaje son independientes (unica aproximacion, ver arriba).
    Output:
        delivery  torch (M,): R[m] en [0, 1]
    """
    n_states    = policy.shape[1]                                    # S
    undelivered = initial_state(trace.n_messages, n_states, policy.dtype)   # (M, S) D[m, s]
    delivery    = torch.zeros(trace.n_messages, dtype=policy.dtype)         # (M,)  R[m], se acumula

    for rows, messages in trace.levels:
        before   = undelivered[messages]                             # (Kv, S) D[m, s] de los mensajes de este nivel
        combos   = policy[rows, :, :NO_TX]                           # (Kv, S, 9) pi[k, s, c]
        # einsum "rnc,rc->rn" (en la cadena: r = copias del nivel, n = estado s): para cada copia y estado,
        # suma sobre c de pi[k, s, c] * r[k, c]
        arrive   = torch.einsum("rnc,rc->rn", combos, survival[rows])     # (Kv, S)
        fail     = combos.sum(dim=2) - arrive                        # (Kv, S) h[k, s] - arrive[k, s]
        # index_add: cada copia suma lo que entrega a su mensaje (un mensaje tiene como mucho una copia por nivel)
        delivery = delivery.index_add(0, messages, (before * arrive).sum(dim=1))
        after    = before * policy[rows, :, NO_TX] + shift_up(before * fail)   # (Kv, S) D nuevo
        undelivered = undelivered.index_copy(0, messages, after)     # (M, S)
    return delivery


def expected_energy(marginal):
    """
    Input:
        marginal   torch (K, 10): pi_bar[k, a], politica marginal de cada copia
    Descripcion:
        Energia de RF esperada: E = suma_k suma_c pi_bar[k, c] * E_c. "No transmitir" gasta 0. Exacta (linealidad).
    Output:
        energy   torch escalar: E, energia esperada de toda la traza (mJ)
    """
    energy_per_copy = marginal[:, :9] @ COMBO_ENERGY.to(marginal.dtype)   # (K,) energia esperada de cada copia
    energy = energy_per_copy.sum()
    return energy


def policy_objective(policy, trace, alpha):
    """
    Input:
        policy   torch (K, S, 10): pi[k, s, a]
        trace    Trace: la traza, una simulacion
        alpha    float en (0, 1): peso de los mensajes unicos frente a la energia (0.98 por defecto)
    Descripcion:
        Junta todos los componentes:
            U    = suma_m R[m]         mensajes unicos esperados
            E    = energia esperada (mJ)
            loss = (1 - alpha) * E - alpha * U       (se minimiza)
    Output:
        dict con
            loss       torch escalar: la loss de la traza
            unique     torch escalar: U
            energy     torch escalar: E (mJ)
            delivery   torch (M,): R[m]
            n_prev     torch (K, S): P[k, s]
            marginal   torch (K, 10): pi_bar[k, a]
            success    torch (K,): probabilidad de que la copia k transmita y sea recibida
                       = suma_c pi_bar[k, c] * r[k, c] (exacta)
    """
    # (K, S) P[k, s]: probabilidad de alcanzar la copia k con n_prev = s
    prob     = n_prev_distribution(policy, trace)

    # (K, 10) pi_bar[k, a]: probabilidad total de cada accion en la copia k, promediando sobre su estado s.
    # Cada fila suma 1. La usan la energia y los vecinos (como interferentes).
    marginal = marginal_policy(policy, prob)

    survival = copy_survival(marginal, trace)                        # (K, 9) r[k, c]
    delivery = message_delivery(policy, survival, trace)             # (M,) R[m]
    unique   = delivery.sum()                                        # U
    energy   = expected_energy(marginal)                             # E (mJ)
    loss     = (1.0 - alpha) * energy - alpha * unique
    success  = (marginal[:, :NO_TX] * survival).sum(dim=1)           # (K,)
    return dict(loss=loss, unique=unique, energy=energy, delivery=delivery, n_prev=prob, marginal=marginal,
                success=success)


# ================================================================ metricas (no entran en la loss)
def first_transmissions(policy, trace):
    """
    Input:
        policy   torch (K, S, 10): pi[k, s, a]
        trace    Trace
    Descripcion:
        P(la PRIMERA transmision del mensaje es la copia k) = z[k] * h[k, 0], con
        z[k] = P(alcanzar k sin haber transmitido) = prod_{copias j anteriores del mismo mensaje} (1 - h[j, 0]),
        recorriendo los mensajes por niveles de vis_idx. Con S >= 2 es lo mismo que P[k, 0] * h[k, 0]; con S = 1 (sin
        memoria) es la unica forma de separar primeras transmisiones de repeticiones, porque todas caen en el estado 0.
    Output:
        first    torch (K,)
    """
    transmit0 = policy[:, 0, :NO_TX].sum(dim=1)                       # (K,) h[k, 0]
    waiting   = torch.ones(trace.n_messages, dtype=policy.dtype)      # (M,) z de cada mensaje en su copia actual
    first     = torch.zeros(trace.n_rows, dtype=policy.dtype)         # (K,)
    for rows, messages in trace.levels:
        h = transmit0[rows]                                           # (Kv,)
        first[rows]       = waiting[messages] * h
        waiting[messages] = waiting[messages] * (1 - h)
    return first


def policy_metrics(policy, trace, alpha):
    """
    Input:
        policy   torch (K, S, 10): pi[k, s, a]
        trace    Trace
        alpha    float en (0, 1)
    Descripcion:
        Calcula U y E con la loss y los pasa a metricas por mensaje de la traza, mas tres metricas de paciencia (todas en
        valor esperado):
            tx_after_first_visible   parte de las transmisiones que se hace en vis_idx >= 1 (espera o repite)
            repeat_share             parte de las transmisiones que son repeticiones (no son la primera del mensaje)
            transmitted_fraction     parte de los mensajes que se transmite al menos una vez
    Output:
        dict con objective = (alpha * U - (1 - alpha) * E) / M (= -loss / M, mayor es mejor), unique_fraction = U / M,
        energy_per_msg = E / M (mJ), unique, energy_J, transmissions (numero esperado de transmisiones de la traza) y
        las tres metricas de paciencia
    """
    result   = policy_objective(policy, trace, alpha)
    unique   = result["unique"].item()
    energy   = result["energy"].item()
    by_state = result["n_prev"] * policy[:, :, :NO_TX].sum(dim=2)     # (K, S) P[k, s] * h[k, s]: alcanza k con s y transmite
    total_tx = float(by_state.sum())
    later    = torch.as_tensor(trace.df["vis_idx"].to_numpy() >= 1)   # (K,)
    first_tx = float(first_transmissions(policy, trace).sum())        # primeras transmisiones = mensajes transmitidos
    return dict(objective=(alpha * unique - (1.0 - alpha) * energy) / trace.n_messages,
                unique_fraction=unique / trace.n_messages,
                energy_per_msg=energy / trace.n_messages,
                unique=unique,
                energy_J=energy / 1000,
                transmissions=total_tx,
                tx_after_first_visible=float(by_state[later].sum()) / max(total_tx, 1e-12),
                repeat_share=(total_tx - first_tx) / max(total_tx, 1e-12),
                transmitted_fraction=first_tx / trace.n_messages)
