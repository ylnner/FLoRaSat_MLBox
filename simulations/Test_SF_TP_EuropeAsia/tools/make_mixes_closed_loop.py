"""
Genera Robustness_closed_loop_SFTP/mixes/mixes_603010_tp_robust.csv del escenario Europa + Asia: las mezclas de los
baselines 60/30/10 (TP 12, 13 y 14 dBm) para EA_670, EA_850 y EA_950.
Copia de Test_SF_TP/Robustness_closed_loop_SFTP/tools/make_mixes.py: solo cambian RAANS (tools/design.py), OUT y este
texto.

Ter_Dlk_KiWan::loadMix busca la fila con:
    split = **.train_or_test del .ini   (no_ml_603010_tp12 / tp13 / tp14)
    alt   = altitude        (670 / 850 / 950)
    raan  = raan            (89, 118, 147, 176, 205, 234)
    seed  = repetition      (0..9)
    
Si no hay fila para la altitud del escenario, la simulacion se detiene al arrancar ("Sin mezcla para split=..."). Por eso
el mixes del lazo cerrado actual (solo alt 670) no sirve para 850 / 950.

Los .ini de FV, RV y Coin usan el split no_ml_603010_tp14.
"""
import csv
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                  # Test_SF_TP_EuropeAsia/
OUT  = os.path.join(ROOT, "Robustness_closed_loop_SFTP", "mixes", "mixes_603010_tp_robust.csv")

ALTS   = (670, 850, 950)                                      # EA_670, EA_850, EA_950
RAANS  = (89, 118, 147, 176, 205, 234)                        # ${myraan = 89, 118, 147, 176, 205, 234} (design.closed_loop_raans)
SEEDS  = range(10)                                            # repeat = 10
P_SF   = (0.6, 0.3, 0.1)                                      # p_sf10, p_sf11, p_sf12
TPS    = (12, 13, 14)                                         # una TP fija por baseline (dBm)
HEADER = "split alt raan seed mix_id p_sf10 p_sf11 p_sf12 p_tp12 p_tp13 p_tp14".split()


def tp_one_hot(tp):
    """
    Input:
        tp      int: TP fija en dBm (12, 13 o 14)
    Descripcion:
        Probabilidades de TP con toda la masa en la TP elegida: (p_tp12, p_tp13, p_tp14).
    Output:
        tupla de 3 enteros (0 / 1) que suma 1
    """
    return tuple(1 if value == tp else 0 for value in TPS)


def build_rows():
    """
    Input:
        (ninguno: usa ALTS, TPS, RAANS y SEEDS)
    Descripcion:
        Una fila por (TP, altitud, raan, seed). mix_id es unico dentro del archivo (0, 1, 2, ...).
    Output:
        rows    lista de listas en el orden de HEADER (3 x 3 x 6 x 10 = 540 filas)
    """
    rows = []
    for tp in TPS:
        for alt in ALTS:
            for raan in RAANS:
                for seed in SEEDS:
                    rows.append([f"no_ml_603010_tp{tp}", alt, raan, seed, len(rows), *P_SF, *tp_one_hot(tp)])
    return rows


def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    rows = build_rows()
    with open(OUT, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)
    print(f"{len(rows)} runs -> {OUT}")


if __name__ == "__main__":
    main()
