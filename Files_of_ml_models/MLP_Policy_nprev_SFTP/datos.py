"""
Lectura de los CSV de FLoRaSat. Cada fila es una transmision (copia de un mensaje) con su SF, TP y resultado rcvOk.

reorder esta vectorizado (sin bucles por simulacion ni por dispositivo)

Columnas que se agregan al leer:
    tp_used   TP usada en dBm (12, 13 o 14); el CSV la trae en W
    combo     combinacion usada, c = 3 * (SF - 10) + (TP - 12)
    visible   True si elevSat >= 10 (sobre la mascara). Solo estas filas pueden llegar.
"""
import os

import numpy as np
import pandas as pd

from config import ELEV_MASK, INPUTS, SF_VALUES, TP_VALUES


def reorder(df):
    """
    Input:
        df   DataFrame leido del CSV
    Descripcion:
        Ordena las filas por simulacion -> dispositivo (en orden de su primera transmision) -> tx_start. Sin bucles:
            1. orden estable por (simulacion, tx_start)
            2. ngroup(sort=False) numera los dispositivos de cada simulacion en orden de aparicion (el de su primera
               transmision, porque las filas ya estan ordenadas por tiempo)
            3. orden estable por (simulacion, ese numero): agrupa cada dispositivo sin perder el orden por tiempo
    Output:
        df   DataFrame reordenado, con indice 0..n-1
    """
    df = df.sort_values(["id_simulation", "tx_start"], kind="stable")
    device_rank = df.groupby(["id_simulation", "srcId"], sort=False).ngroup().to_numpy()
    df = df.assign(_device_rank=device_rank).sort_values(["id_simulation", "_device_rank"], kind="stable")
    return df.drop(columns="_device_rank").reset_index(drop=True)


def load_split(folder, seed, split):
    """
    Input:
        folder   carpeta con seed_<seed>_final_<split>_data_transmission.csv
        seed     int
        split    "train", "val" o "test"
    Descripcion:
        Lee el split y agrega tp_used, combo y visible.
    Output:
        df       DataFrame con todas las filas (visibles y no visibles)
    """
    path = os.path.join(folder, f"seed_{seed}_final_{split}_data_transmission.csv")
    df   = reorder(pd.read_csv(path))

    assert not df[INPUTS + ["rcvOk", "loraSF", "loraTP"]].isna().any().any(), f"NaN en {path}"

    # TP: W -> dBm
    df["tp_used"] = (10 * np.log10(df["loraTP"] * 1000)).round()
    assert set(df["loraSF"].unique()) <= set(SF_VALUES)
    assert set(df["tp_used"].unique()) <= set(TP_VALUES)

    # Combinacion usada (0..8)
    i_sf        = np.searchsorted(SF_VALUES, df["loraSF"])
    i_tp        = np.searchsorted(TP_VALUES, df["tp_used"])
    df["combo"] = 3 * i_sf + i_tp

    # Sobre la mascara. belowMask lo decide la elevacion (tolerancia de redondeo en el borde)
    df["visible"] = df["belowMask"].values == 0
    bad = df["visible"].values != (df["elevSat"].values >= ELEV_MASK)
    assert (np.abs(df["elevSat"].values[bad] - ELEV_MASK) < 1e-3).all(), "belowMask incoherente con elevSat"
    return df
