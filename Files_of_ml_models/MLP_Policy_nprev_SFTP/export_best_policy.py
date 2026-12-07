"""
Elige la mejor seed del MLP de politica con memoria para cada alpha y la exporta a TorchScript para integrarla en FLoRaSat.

Selecciona la seed con mayor val_objective = (alpha * U - (1 - alpha) * E) / M en validacion, 
la misma metrica de early stopping. Solo se comparan seeds del mismo N y el mismo alpha (el objetivo
depende de alpha).

Integracion en FLoRaSat: la red tiene 7 entradas (dopplerShift, elevSat, latDev, longDev, alt, vis_idx, n_prev); raan
NO es entrada. El nodo debe armar el vector de entrada en ese orden (ver "inputs" en scaler.json).

Parametros:
    --N        densidad (numero de nodos)                      (por defecto 1000)
    --alphas   valores de alpha a exportar, en (0, 1)    (por defecto los de policy_config.DEFAULT_ALPHAS)
    --run_name subcarpeta de resultados del entrenamiento     (por defecto ninguna)

Lee:     /resultados/N_<N>/alpha_<alpha>/[<run_name>/]models/seed_k.pth y seed_k.json
         (los crea train_mlp_policy.py)
Escribe: /resultados/N_<N>/alpha_<alpha>/[<run_name>/]best_seed/
    mlp_policy_N<N>_alpha<alpha>_scripted.pt
        red en TorchScript, en float32 (FLoRaSat crea los tensores con torch::kFloat32).
        Entrada: (batch, 7) YA normalizada, en el orden de "inputs" (sin raan; la ultima es n_prev).
        Salida:  (batch, 10) logits. Se aplica SOFTMAX (no sigmoid) -> probabilidad de cada accion; despues se SORTEA.
    scaler.json
        inputs, mean, scale, outputs, como usar la salida y datos de la eleccion
    seed_k.pth
        copia de los pesos originales (float64)
    selection.csv
        todas las seeds con su metrica de val, para revisar la eleccion

Comprobacion: las probabilidades del TorchScript (float32) deben coincidir con las del .pth (float64) en todas las filas
reales de val de la seed elegida, con cada valor posible de n_prev.

Uso:
    python export_best_policy.py --N 1000
    python export_best_policy.py --N 1000 --alphas 0.98
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import argparse
import json
import shutil

import numpy as np
import pandas as pd
import torch

from config import SEEDS, raw_dir, results_dir
from global_funcs import scale
from MLPPolicyModel import MLPPolicyModel, load_policy_model
from policy_config import ACTION_NAMES, DEFAULT_ALPHAS, POLICY_INPUTS
from traces import load_traces, nprev_inputs

# Diferencia maxima permitida entre las probabilidades float32 y float64
MAX_PROB_DIFF = 1e-5


def read_seeds(models_dir):
    """
    Input:
        models_dir   carpeta models/ de un alpha
    Descripcion:
        Lee el .json de cada seed entrenada y arma una tabla con sus metricas de validacion.
    Output:
        seeds        DataFrame: una fila por seed con seed, val_objective, val_unique_fraction, val_energy_per_msg,
                     best_epoch y data_dir. Vacio si no hay modelos.
    """
    rows = []
    for seed in SEEDS:
        path = os.path.join(models_dir, f"seed_{seed}.json")
        if not os.path.exists(path):
            continue
        with open(path) as f:
            info = json.load(f)
        rows.append(dict(seed=seed,
                         val_objective=info["val_objective"],
                         val_unique_fraction=info["val_unique_fraction"],
                         val_energy_per_msg=info["val_energy_per_msg"],
                         best_epoch=info["best_epoch"],
                         data_dir=info.get("data_dir")))
    return pd.DataFrame(rows)


def make_float32_scripted(model):
    """
    Input:
        model      MLPPolicyModel en float64 (7 entradas)
    Descripcion:
        Copia la red a float32 (lo que usa FLoRaSat) y la convierte a TorchScript.
        torch.jit.script traduce el forward de la red a un programa que libtorch (C++) puede cargar con torch::jit::load,
        sin necesitar Python.
    Output:
        scripted   modulo TorchScript en float32, en modo evaluacion
    """
    model_32 = MLPPolicyModel()                       # se crea en float32 (el tipo por defecto)
    state_32 = {}
    for name, tensor in model.state_dict().items():
        state_32[name] = tensor.float()               # .float() convierte cada tensor de pesos a float32
    model_32.load_state_dict(state_32)
    model_32.eval()
    return torch.jit.script(model_32)


def check_scripted(model, scripted, info, data_dir, seed):
    """
    Input:
        model      MLPPolicyModel original en float64
        scripted   TorchScript en float32 (ya guardado y vuelto a cargar)
        info       dict de seed_k.json (mean y scale de la normalizacion, n_prev_states)
        data_dir   carpeta de los CSV
        seed       int: seed del split (las trazas de val de esa seed)
    Descripcion:
        Compara, en todas las filas reales de val y con cada valor posible de n_prev, las probabilidades de cada accion
        (softmax de los logits) que dan la red original y el TorchScript. Tambien compara la accion mas probable.
    Output:
        max_diff   float: maxima diferencia absoluta de probabilidad
        n_rows     int: filas comparadas
        same_top   float: fraccion de filas con la misma accion mas probable
    """
    mean = np.array(info["mean"])
    std  = np.array(info["scale"])

    max_diff = 0.0
    n_rows   = 0
    n_same   = 0
    for trace in load_traces(data_dir, seed, "val"):
        # np.float32 (K * S, 7) normalizado: cada copia con n_prev = 0, 1, ...
        x = scale(nprev_inputs(trace.inputs, info["n_prev_states"]), mean, std).reshape(-1, len(POLICY_INPUTS))
        with torch.no_grad():
            prob_64 = torch.softmax(model(torch.as_tensor(x, dtype=torch.float64)), dim=1)
            prob_32 = torch.softmax(scripted(torch.as_tensor(x, dtype=torch.float32)), dim=1).double()
        diff = (prob_64 - prob_32).abs().max().item()
        max_diff = max(max_diff, diff)
        n_rows  += len(x)
        n_same  += int((prob_64.argmax(dim=1) == prob_32.argmax(dim=1)).sum())
    return max_diff, n_rows, n_same / n_rows


def export_alpha(N, alpha, run_name=""):
    """
    Input:
        N          int: densidad
        alpha      float: alpha a exportar
        run_name   str: subcarpeta de resultados del entrenamiento ("" = ninguna)
    Descripcion:
        Elige la mejor seed del alpha por val_objective, la exporta a TorchScript float32, comprueba que da las mismas
        probabilidades que el .pth y escribe scaler.json, la copia del .pth y selection.csv en best_seed/.
    Output:
        summary   dict con alpha, seed elegida y metricas de val de esa seed (None si no hay modelos)
    """
    sub        = [run_name] if run_name else []
    models_dir = results_dir(N, f"alpha_{alpha:g}", *sub, "models", create=False)
    seeds = read_seeds(models_dir)
    if len(seeds) == 0:
        print(f"alpha {alpha:g}: no hay modelos en {models_dir}")
        return None
    if len(seeds) < len(SEEDS):
        print(f"alpha {alpha:g}: aviso, solo hay {len(seeds)} de {len(SEEDS)} seeds entrenadas")

    # Mejor seed: mayor objetivo en val
    best_row = seeds.loc[seeds["val_objective"].idxmax()]
    seed     = int(best_row["seed"])
    seeds["chosen"] = seeds["seed"] == seed

    # Carpeta de salida limpia
    out = results_dir(N, f"alpha_{alpha:g}", *sub, "best_seed")
    for name in os.listdir(out):
        os.remove(os.path.join(out, name))

    # TorchScript en float32
    model, info = load_policy_model(models_dir, seed)
    pt_name  = f"mlp_policy_N{N}_alpha{alpha:g}_scripted.pt"
    scripted = make_float32_scripted(model)
    scripted.save(os.path.join(out, pt_name))

    # Comprobacion con el archivo guardado (se vuelve a cargar, como hara FLoRaSat)
    data_dir = best_row["data_dir"] or raw_dir(N)
    loaded   = torch.jit.load(os.path.join(out, pt_name))
    max_diff, n_rows, same_top = check_scripted(model, loaded, info, data_dir, seed)
    assert max_diff < MAX_PROB_DIFF, f"alpha {alpha:g}: TorchScript y .pth dan probabilidades distintas (max {max_diff:.2e})"

    # Scaler y metadatos para FLoRaSat
    scaler = dict(
        inputs   = POLICY_INPUTS,
        mean     = [float(m) for m in info["mean"]],
        scale    = [float(s) for s in info["scale"]],
        outputs  = ACTION_NAMES,
        dtype    = "float32",
        n_prev_states = info["n_prev_states"],
        how_to_use = [
            "1. Solo si elevSat >= 10: si no, no transmitir (la red se entreno solo con copias visibles).",
            "2. Entradas en el orden de 'inputs'; vis_idx = numero de oportunidades visibles (elevSat >= 10) anteriores "
            "del mismo mensaje: 0 en la primera visible, 1 en la segunda, ... (se reinicia con cada mensaje nuevo).",
            "3. n_prev (ultima entrada) = numero de veces que el nodo YA transmitio el mensaje actual (0 si todavia no "
            "lo transmitio; se reinicia con cada mensaje nuevo; sube en 1 cada vez que transmite, llegue o no). Se pasa "
            f"min(n_prev, {info['n_prev_states'] - 1}).",
            "4. Normalizar todas las entradas (tambien n_prev): z = (x - mean) / scale.",
            "5. Salida = 10 logits -> SOFTMAX (no sigmoid) -> probabilidad de cada accion; suman 1.",
            "6. SORTEAR una accion con esas probabilidades (u ~ Uniforme(0,1) con un RNG propio; se elige la accion "
            "cuyo tramo acumulado contiene u). No usar argmax: la red se optimizo para el resultado del sorteo.",
            "7. Accion a: si a == 9 no transmitir; si no, SF = 10 + a // 3 y TP = 12 + a % 3 (dBm). Si transmite, "
            "n_prev += 1.",
        ],
        model      = "mlp_policy_nprev",
        N          = N,
        alpha      = alpha,
        seed       = seed,
        criterion  = "val_objective = (alpha * U - (1 - alpha) * E) / M",
        val_objective       = float(best_row["val_objective"]),
        val_unique_fraction = float(best_row["val_unique_fraction"]),
        val_energy_per_msg  = float(best_row["val_energy_per_msg"]),
        best_epoch = int(best_row["best_epoch"]),
        data_dir   = data_dir,
        check_max_prob_diff = max_diff,
    )
    scaler_name  = f"scaler_alpha{alpha:g}.json"
    with open(os.path.join(out, scaler_name), "w") as f:
        json.dump(scaler, f, indent=2)
    shutil.copy2(os.path.join(models_dir, f"seed_{seed}.pth"), out)
    seeds.round(6).to_csv(os.path.join(out, "selection.csv"), index=False)

    # 6. Resumen por pantalla
    print(f"\nalpha {alpha:g}: {len(seeds)} seeds")
    print(seeds[["seed", "val_objective", "val_unique_fraction", "val_energy_per_msg", "best_epoch", "chosen"]]
          .round(4).to_string(index=False))
    print(f"Elegida: seed {seed} (val_objective {best_row['val_objective']:.4f}; media {seeds['val_objective'].mean():.4f})")
    print(f"TorchScript float32 = .pth float64 en {n_rows} filas de val: max diferencia de probabilidad {max_diff:.1e}, "
          f"misma accion mas probable en {100 * same_top:.2f} %")
    print(f"Exportado en {out}: {', '.join(sorted(os.listdir(out)))}")

    return dict(alpha=alpha, seed=seed, val_objective=best_row["val_objective"],
                val_unique_fraction=best_row["val_unique_fraction"], val_energy_per_msg=best_row["val_energy_per_msg"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--N", type=int, default=1000)
    parser.add_argument("--alphas", type=float, nargs="+", default=DEFAULT_ALPHAS)
    parser.add_argument("--run_name", default="")
    args = parser.parse_args()
    torch.set_default_dtype(torch.float32)

    summaries = []
    for alpha in args.alphas:
        summary = export_alpha(args.N, alpha, args.run_name)
        if summary is not None:
            summaries.append(summary)

    if summaries:
        print("\nResumen (val de la seed elegida; el objetivo no se compara entre alphas):")
        print(pd.DataFrame(summaries).round(4).to_string(index=False))


if __name__ == "__main__":
    main()
