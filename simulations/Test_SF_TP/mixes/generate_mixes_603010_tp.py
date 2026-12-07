"""
Genera mixes_603010_tp.csv: los baselines sin ML del lazo cerrado con el sorteo 60/30/10 de SF y una TP fija.

    no_ml_603010_tp12   SF10 0.6, SF11 0.3, SF12 0.1, siempre TP 12 dBm
    no_ml_603010_tp13   SF10 0.6, SF11 0.3, SF12 0.1, siempre TP 13 dBm
    no_ml_603010_tp14   SF10 0.6, SF11 0.3, SF12 0.1, siempre TP 14 dBm

Formato: el mismo que mixes.csv (lo lee Ter_Dlk_KiWan::loadMix). Una fila por corrida (split, alt, raan, seed); loadMix
busca la fila con split = train_or_test del .ini, la altitud y la RAAN del satelite y seed = repetition. La mezcla no
depende de Ntx, asi que una fila sirve para todas las ventanas (Ntx = 1..8) de esa corrida.

python generate_mixes_603010_tp.py                  # un solo archivo con los 3 baselines (mixes_603010_tp.csv)
python generate_mixes_603010_tp.py --per_tp         # ademas, un archivo por TP (mixes_603010_tp12.csv, ...)
"""
import argparse
import csv
import os

SEEDS  = range(10)                                   # repetition 0..9 (repeat = 10 en el .ini)
ALT    = 670                                         # altitud del lazo cerrado
RAANS  = (85, 95, 105, 115, 125)                     # ${myraan = 85, 95, 105, 115, 125} del .ini
P_SF   = (0.6, 0.3, 0.1)                             # sorteo 60/30/10: p_sf10, p_sf11, p_sf12
TPS    = (12, 13, 14)                                # una TP fija por baseline (dBm)
HEADER = "split alt raan seed mix_id p_sf10 p_sf11 p_sf12 p_tp12 p_tp13 p_tp14".split()


def tp_one_hot(tp):
    """
    Input:
        tp      int: TP fija en dBm (12, 13 o 14)
    Descripcion:
        Probabilidades de TP con toda la masa en la TP elegida: (p_tp12, p_tp13, p_tp14).
    Output:
        tupla de 3 floats que suma 1
    """
    return tuple(1 if value == tp else 0 for value in TPS)


def split_name(tp):
    """Nombre del split del baseline: debe ser igual a **.train_or_test del .ini (por ejemplo no_ml_603010_tp12)."""
    return f"no_ml_603010_tp{tp}"


def build_rows(tps=TPS):
    """
    Input:
        tps     TPs a incluir
    Descripcion:
        Una fila por (TP, RAAN, seed). mix_id es unico dentro del archivo (0, 1, 2, ...).
    Output:
        rows    lista de listas en el orden de HEADER
    """
    rows = []
    for tp in tps:
        for raan in RAANS:
            for seed in SEEDS:
                rows.append([split_name(tp), ALT, raan, seed, len(rows), *P_SF, *tp_one_hot(tp)])
    return rows


def write_csv(path, rows):
    """Escribe la cabecera y las filas en path."""
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        writer.writerows(rows)
    print(f"{len(rows)} corridas -> {path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--per_tp", action="store_true", help="File for each TP")
    args = parser.parse_args()

    folder = os.path.dirname(os.path.abspath(__file__))

    # Un solo archivo con los tres baselines: los tres .ini pueden apuntar a el (cada uno elige su split)
    write_csv(os.path.join(folder, "mixes_603010_tp.csv"), build_rows())

    # Un archivo por TP (mismo formato), por si cada .ini apunta a su propio archivo
    if args.per_tp:
        for tp in TPS:
            write_csv(os.path.join(folder, f"mixes_603010_tp{tp}.csv"), build_rows((tp,)))


if __name__ == "__main__":
    main()
