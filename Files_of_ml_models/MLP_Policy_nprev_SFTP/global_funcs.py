"""
Funciones pequenhas compartidas: semillas, hilos y normalizacion.
"""
import random

import numpy as np
import torch


def set_seed(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def set_threads(threads):
    """
    Input:
        threads   int: hilos de torch de este proceso
    Descripcion:
        torch.set_num_threads fija los hilos de las operaciones de torch (sobrescribe OMP_NUM_THREADS = 1 que ponen los
        scripts al arrancar). Con 4 hilos un paso es ~2.3 veces mas rapido que con 1 y el resultado es el mismo.
    Output:
        (nada)
    """
    torch.set_num_threads(threads)


def scale(X, mean, std):
    """Normaliza con la media y desviacion de train (lo que hace StandardScaler)."""
    return ((X - mean) / std).astype(np.float32)
