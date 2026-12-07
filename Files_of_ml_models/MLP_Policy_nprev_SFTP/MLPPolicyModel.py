"""
MLP de politica (capas ocultas 64 -> 32, ReLU, dropout 0.1):
    - 6 entradas: las 4 variables locales + vis_idx + n_prev (veces que el nodo ya transmitio el mensaje)
    - 10 salidas: una por combinacion SF/TP y una para "no transmitir". Con softmax (policy_loss.policy_from_logits) dan
      la probabilidad de cada accion; en el nodo se sortea una accion con esas probabilidades (no se toma el argmax).

La red es un MLP comun; lo particular es la loss (policy_loss.policy_objective) y como se usa en el nodo.

Notacion (K, S; pi[k, s, a]): ver la convencion al inicio de policy_loss.py.
"""
import json
import os

import torch
import torch.nn as nn

from config import DROPOUT, HIDDEN
from policy_config import N_ACTIONS, POLICY_INPUTS


class MLPPolicyModel(nn.Module):
    def __init__(self, n_inputs=len(POLICY_INPUTS), hidden_dims=HIDDEN, dropout=DROPOUT):
        """
        Input:
            n_inputs      int: numero de entradas (7)
            hidden_dims   tupla: neuronas de cada capa oculta (64, 32)
            dropout       float: probabilidad de dropout despues de cada capa oculta
        Descripcion:
            Cuerpo Linear -> ReLU -> Dropout por cada capa oculta, y una capa de salida con 10 logits.
        Output:
            (constructor) el modelo
        """
        super().__init__()

        layers = []
        in_dim = n_inputs
        for hidden in hidden_dims:
            layers.append(nn.Linear(in_dim, hidden))
            layers.append(nn.ReLU())
            layers.append(nn.Dropout(dropout))
            in_dim = hidden
        self.body = nn.Sequential(*layers)

        # Salida: un logit por accion (9 combinaciones + no transmitir)
        self.head = nn.Linear(in_dim, N_ACTIONS)

    def forward(self, x):
        """
        Input:
            x        torch (..., 7): entradas YA normalizadas. En el entrenamiento es (K, S, 7): una fila por copia k y
                     por estado s de n_prev; en el nodo es (1, 7).
        Descripcion:
            Pasa las entradas por el cuerpo y la capa de salida. nn.Linear actua sobre el ultimo eje, asi que acepta
            cualquier numero de ejes delante.
        Output:
            logits   torch (..., 10): un logit por accion (sin softmax); (K, S, 10) en el entrenamiento
        """
        hidden = self.body(x)
        logits = self.head(hidden)
        return logits


def load_policy_model(folder, seed):
    """
    Input:
        folder   carpeta models/ de un alpha (la que escribe train_mlp_policy.py)
        seed     int
    Descripcion:
        Carga los pesos y el .json (normalizacion, estados de n_prev, metricas) guardados por train_mlp_policy.py.
    Output:
        model    MLPPolicyModel en float64 y en modo evaluacion (dropout apagado)
        info     dict con el contenido de seed_k.json (mean, scale, n_prev_states, alpha, ...)
    """
    with open(os.path.join(folder, f"seed_{seed}.json")) as f:
        info = json.load(f)
    model = MLPPolicyModel(n_inputs=len(info["inputs"])).double()
    model.load_state_dict(torch.load(os.path.join(folder, f"seed_{seed}.pth")))
    model.eval()
    return model, info
