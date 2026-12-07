"""
Entrena el MLP de politica con memoria (n_prev) con la loss
    loss = (1 - alpha) * E - alpha * U        (E = energia esperada en mJ, U = mensajes unicos esperados)

Una red por (seed, alpha).
    Datos      los CSV de FLoRaSat (config.raw_dir(N)). Cada id_simulation es una traza (una corrida completa); se usan
               solo las filas visibles. Train, val y test son corridas distintas.

    Entradas   las variables locales (sin raan, ni alt) + vis_idx + n_prev (POLICY_INPUTS), normalizadas con train. 
                Para cada copia se arman S filas (S = n_prev_states), una por cada valor posible de n_prev 
                (la loss necesita todos los historiales). 
                
                Con S = 1 no hay memoria (n_prev siempre 0)
    Salidas    10 logits -> softmax: probabilidad de cada combinacion SF/TP y de "no transmitir"

    Pasos
        0- Al cargar cada traza se calculan una sola vez las constantes de la fisica (L, la tabla de patrones de danho y
           los niveles de vis_idx). 
           La tabla de patrones hace que cada paso sea ~3 veces mas rapido

        1- Pesos aleatorios: la epoca 0 del historial es la red inicial.

        2- Entrenamiento: 
            en cada paso se toma UNA traza  de train, 
            se calcula loss / M (M = mensajes de la traza) 
            y se actualizan los pesos.            
        
        La loss no se puede partir por filas porque las copias que se solapan se afectan entre si, y las
        copias de un mismo mensaje se encadenan por n_prev.

        3- Early Stoppoing 30 por el objetivo medio en val: (alpha * U - (1 - alpha) * E) / M, mas alto es mejor.

Notacion (K, M, S; pi[k, s, a]): ver la convencion al inicio de policy_loss.py.

Parametros:
    --N                   densidad
    --raw_dir             carpeta de los CSV (por defecto config.raw_dir(N))
    --seeds               seeds a entrenar (por defecto 0..9)
    --alphas              valores de alpha en (0, 1) (por defecto 0.98)
    --epochs              maximo de epocas (por defecto policy_config.MAX_EPOCHS = 300)
    --n_prev_states       estados de n_prev S (por defecto 3; 1 = control sin memoria)
    --run_name            subcarpeta de resultados (por defecto ninguna)
    --workers             procesos en paralelo (por defecto 5)
    --threads             hilos de torch por proceso (por defecto 4)

Output en /resultados/N_<N>/alpha_<alpha>/[<run_name>/]models/:
    seed_k.pth            pesos
    seed_k.json           entradas, salidas, normalizacion, estados de n_prev, alpha, mejor epoca y metricas de val
    seed_k_history.csv    metricas de val por epoca (la epoca 0 es la red con pesos aleatorios), incluidas las de
                          paciencia: tx_after_first_visible, repeat_share y transmitted_fraction

python train_mlp_policy.py --N 1000 --seeds 0 1 2 3
python train_mlp_policy.py --N 1000 --seeds 0 --epochs 3 --workers 1
python train_mlp_policy.py --N 1000 --seeds 0 --n_prev_states 1 --run_name control_no_memory
"""
import os
import sys

for _v in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ.setdefault(_v, "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))     # los modulos de esta carpeta, aunque se llame desde otra

import argparse
import concurrent.futures as cf
import copy
import json
import multiprocessing as mp
import time

import numpy as np
import pandas as pd
import torch
from sklearn.preprocessing import StandardScaler

from config import LR, PATIENCE, SEEDS, results_dir, str_n
from global_funcs import scale, set_seed, set_threads
from MLPPolicyModel import MLPPolicyModel
from policy_config import (ACTION_NAMES, DEFAULT_ALPHAS, DEFAULT_THREADS, DEFAULT_WORKERS, MAX_EPOCHS, N_PREV_STATES,
                           POLICY_INPUTS)
from policy_loss import policy_from_logits, policy_metrics, policy_objective
from traces import load_traces, nprev_inputs, stack_inputs


def inputs_as_tensors(traces, mean, std, n_states):
    """
    Input:
        traces      lista de Trace
        mean, std   np.array (7,): normalizacion calculada con train
        n_states    int: S
    Descripcion:
        Arma las entradas con n_prev de cada traza, las normaliza y las pasa a tensores float64
        (toda la loss se calcula en float64).
    Output:
        x_list      lista de torch.float64 (K, S, 7), una por traza (K de esa traza), en el mismo orden que traces
    """
    x_list = []
    for trace in traces:
        # nprev_inputs da (K, S, 7): cada copia repetida S veces con n_prev = 0 .. S-1, normalizada con mean y std de train
        x = scale(nprev_inputs(trace.inputs, n_states), mean, std)
        x_list.append(torch.as_tensor(x, dtype=torch.float64))
    return x_list


def evaluate(model, traces, x_list, alpha):
    """
    Input:
        model    MLPPolicyModel
        traces   lista de Trace
        x_list   lista de torch.float64 (K, S, 7): entradas normalizadas de cada traza
        alpha    float en (0, 1)
    Descripcion:
        Calcula, sin dropout y sin gradiente, la loss en cada traza y promedia por traza.
    Output:
        dict con las metricas de policy_loss.policy_metrics promediadas por traza:
            objective        media de (alpha * U - (1 - alpha) * E) / M: lo que se quiere maximizar
            unique_fraction  media de U / M: fraccion de mensajes que llega
            energy_per_msg   media de E / M (mJ por mensaje con alguna copia visible)
            unique           media de U (mensajes unicos esperados por traza)
            energy_J         media de E en J
            tx_after_first_visible, repeat_share, transmitted_fraction   metricas de paciencia
    """
    model.eval()
    rows = []
    with torch.no_grad():
        for trace, x in zip(traces, x_list):

            # model(x): (K, S, 7) -> (K, S, 10) logits.
            # policy_from_logits: softmax sobre el ultimo eje (cada fila suma 1); si la copia esta bajo la mascara
            # (elevacion < 10) fuerza "no transmitir" con probabilidad 1 en todos sus estados.
            # (K, S, 10) pi[k, s, a] = probabilidad de que la copia k tome la accion a si n_prev = s
            policy = policy_from_logits(model(x), trace.elevation)

            rows.append(policy_metrics(policy, trace, alpha))
    model.train()
    return pd.DataFrame(rows).mean().to_dict()


def train_model(train_traces, x_train, val_traces, x_val, alpha, seed, epochs):
    """
    Input:
        train_traces, x_train   trazas de train y sus entradas normalizadas
        val_traces, x_val       trazas de val y sus entradas normalizadas
        alpha                   float en (0, 1): peso de U frente a E
        seed                    int: fija los pesos iniciales y el orden de las trazas
        epochs                  maximo de epocas
    Descripcion:
        Entrenamiento con la loss con memoria desde pesos aleatorios + parada temprana por el objetivo de val.
    Output:
        model        la red con los pesos de la mejor epoca
        best         dict de metricas de val de la mejor epoca
        best_epoch   int (0 = la red inicial fue la mejor)
        history      DataFrame con las metricas de val por epoca
    """
    set_seed(seed)
    # .double convierte todo a float64
    model     = MLPPolicyModel().double()
    optimizer = torch.optim.Adam(model.parameters(), lr=LR)
    rng       = np.random.default_rng(seed)

    # Red inicial (pesos aleatorios)
    best       = evaluate(model, val_traces, x_val, alpha)
    best_state = copy.deepcopy(model.state_dict())
    best_epoch = 0
    history    = [dict(epoch=0, train_loss=np.nan, **best)]
    epochs_no_improve = 0

    # Entrenamiento con la loss con memoria
    for epoch in range(1, epochs + 1):
        model.train()
        order = rng.permutation(len(train_traces))                   # orden aleatorio de las trazas en cada epoca
        train_losses = []
        for index in order:
            # la traza de este paso (una traza = una simulacion completa)
            trace  = train_traces[index]

            # model(x_train[index]): nn.Linear acepta (K, S, 7), aplica la red a cada copia y estado -> (K, S, 10) logits.
            # policy_from_logits: softmax y "no transmitir" forzado si elevSat < 10 -> (K, S, 10) pi[k, s, a]
            policy = policy_from_logits(model(x_train[index]), trace.elevation)
            loss   = policy_objective(policy, trace, alpha)["loss"] / trace.n_messages
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            train_losses.append(loss.item())

        # Validacion y parada temprana
        val = evaluate(model, val_traces, x_val, alpha)
        history.append(dict(epoch=epoch, train_loss=float(np.mean(train_losses)), **val))
        if val["objective"] > best["objective"]:
            best       = val
            best_state = copy.deepcopy(model.state_dict())
            best_epoch = epoch
            epochs_no_improve = 0
        else:
            epochs_no_improve += 1
            if epochs_no_improve >= PATIENCE:
                break

    model.load_state_dict(best_state)
    model.eval()
    return model, best, best_epoch, pd.DataFrame(history)


def save_policy_model(model, folder, seed, mean, std, history, n_states, **meta):
    """
    Input:
        model     red entrenada
        folder    carpeta de salida
        seed      int
        mean, std normalizacion de train
        history   DataFrame de metricas por epoca
        n_states  int: S
        meta      metadatos para el .json (alpha, mejor epoca, metricas, ...)
    Descripcion:
        Guarda seed_k.pth (pesos), seed_k.json (entradas, salidas, normalizacion, estados de n_prev y metadatos) y
        seed_k_history.csv.
    Output:
        (nada)
    """
    os.makedirs(folder, exist_ok=True)
    stem = f"seed_{seed}"
    torch.save(model.state_dict(), os.path.join(folder, stem + ".pth"))
    info = dict(seed=seed, inputs=POLICY_INPUTS, outputs=ACTION_NAMES,
                mean=[float(m) for m in mean], scale=[float(s) for s in std], n_prev_states=n_states,
                n_prev="veces que el nodo ya transmitio el mensaje actual; se usa min(n_prev, n_prev_states - 1) y se "
                       "normaliza con mean/scale como las demas entradas",
                salida="logits; softmax -> probabilidad de cada accion; el nodo sortea una accion", **meta)
    with open(os.path.join(folder, stem + ".json"), "w") as f:
        json.dump(info, f, indent=2)
    history.round(6).to_csv(os.path.join(folder, stem + "_history.csv"), index=False)


def train_one(job):
    """
    Input:
        job   dict con seed, alpha, N, data_dir, epochs, n_states, run_name, threads
    Descripcion:
        Entrena y guarda la red de una seed y un alpha.
    Output:
        tupla (seed, alpha, mejor epoca, metricas de val de la mejor epoca, metricas de val de la red inicial, segundos)
    """
    seed, alpha, N, n_states = job["seed"], job["alpha"], job["N"], job["n_states"]
    set_threads(job["threads"])
    torch.set_default_dtype(torch.float64)
    t0 = time.time()

    # Listas de Trace
    train_traces = load_traces(job["data_dir"], seed, "train")
    val_traces   = load_traces(job["data_dir"], seed, "val")

    # Normalizacion con la media y desviacion de train (StandardScaler deja escala 1 si una entrada es constante)
    scaler    = StandardScaler().fit(stack_inputs(train_traces, n_states))
    mean, std = scaler.mean_, scaler.scale_

    # Listas de torch.float64 (K, S, 7), una por traza: entradas extendidas a los S estados de n_prev y normalizadas
    # con mean y std de train
    x_train   = inputs_as_tensors(train_traces, mean, std, n_states)
    x_val     = inputs_as_tensors(val_traces, mean, std, n_states)

    model, best, best_epoch, history = train_model(train_traces, x_train, val_traces, x_val, alpha, seed, job["epochs"])
    initial = history.iloc[0].to_dict()

    sub    = [job["run_name"]] if job["run_name"] else []
    folder = results_dir(N, f"alpha_{alpha:g}", *sub, "models")
    save_policy_model(model, folder, seed, mean, std, history, n_states,
                      N=N, alpha=alpha, data_dir=job["data_dir"],
                      n_train_traces=len(train_traces), n_val_traces=len(val_traces),
                      train_traces=[t.name for t in train_traces], val_traces=[t.name for t in val_traces],
                      best_epoch=best_epoch,
                      val_objective=best["objective"], val_unique_fraction=best["unique_fraction"],
                      val_energy_per_msg=best["energy_per_msg"],
                      val_tx_after_first_visible=best["tx_after_first_visible"],
                      val_repeat_share=best["repeat_share"], val_transmitted_fraction=best["transmitted_fraction"],
                      initial_val_objective=initial["objective"], secs=time.time() - t0)
    return seed, alpha, best_epoch, best, initial, time.time() - t0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--N", type=int, default=1000, help="Number of devices, default 1000")
    parser.add_argument("--seeds", type=int, nargs="+", default=SEEDS)
    parser.add_argument("--alphas", type=float, nargs="+", default=DEFAULT_ALPHAS)
    parser.add_argument("--epochs", type=int, default=MAX_EPOCHS)
    parser.add_argument("--n_prev_states", type=int, default=N_PREV_STATES, help="S; 1 = no memory")
    parser.add_argument("--run_name", default="", help="subfolder name")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--threads", type=int, default=DEFAULT_THREADS, help="torch threads by process")
    args = parser.parse_args()
    assert args.n_prev_states >= 1
    
    #######################################################
    #######################################################
    #######################################################
    ### importante para ejecutar con otra data
    ### ACHF
    ### Se debe cambiar la ruta del path aca
    ### y tambien en config.py en la funcion raw_dir(N):
    #data_dir = '/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP/results/N_1000/SFTP_TransmissionStatistics/repetitions'
    #data_dir = '/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP_EuropeAsia/results/N_1200/SFTP_TransmissionStatistics/repetitions'
    data_dir = "/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox/simulations/Test_SF_TP_EuropeAsia/results/N_3000/SFTP_TransmissionStatistics/repetitions"

    print(f"Default alphas: {DEFAULT_ALPHAS}")
    print(f"MLP de politica con n_prev ({args.n_prev_states} estados), pesos aleatorios, {str_n(args.N)}, "
          f"alphas {args.alphas}, seeds {args.seeds}, corrida '{args.run_name}', datos: {data_dir}", flush=True)
    t0 = time.time()
    
    jobs = [dict(seed=seed, 
                 alpha=alpha, 
                 N=args.N, 
                 data_dir=data_dir, 
                 epochs=args.epochs, 
                 n_states=args.n_prev_states,
                 run_name=args.run_name, 
                 threads=args.threads)
            for alpha in args.alphas for seed in args.seeds]
    with cf.ProcessPoolExecutor(args.workers, mp_context=mp.get_context("spawn")) as pool:
        for seed, alpha, epoch, best, initial, secs in pool.map(train_one, jobs):
            print(f"alpha {alpha:g}, seed {seed}: mejor epoca {epoch} ({secs:.0f} s)", flush=True)
            for name, values in (("mejor epoca", best), ("red inicial", initial)):
                print(f"    {name:12s} val objetivo {values['objective']:8.4f} | llegan {100 * values['unique_fraction']:5.1f} % "
                      f"de los mensajes | {values['energy_per_msg']:5.1f} mJ por mensaje | se transmite el "
                      f"{100 * values['transmitted_fraction']:5.1f} % | tx despues de la 1a visible "
                      f"{100 * values['tx_after_first_visible']:5.1f} % | repeticiones {100 * values['repeat_share']:5.1f} %",
                      flush=True)
    print(f"fin: {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    main()
