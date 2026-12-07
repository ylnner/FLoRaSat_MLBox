"""
Diseno del escenario Europa + Asia (N = 1200): orbitas, RAAN por split y mapas de hotspots.

Es la unica fuente de verdad: make_devices.py, make_mixes (mixes/generate_mixes.py), make_inis.py y verify.py leen de aqui.

Region considerada: longitud -25 a 150, latitud 5 a 71 (Europa + Asia, sin Africa; incluye mar).

Orbitas (inclinacion 98, epochDay = baseDay = 1.5, como Test_SF_TP):
    - Cada generacion conserva su altitud y la direccion de su paso (G2 ascendente, el resto descendente).
    - Un paso cubre una franja de ~45-55 grados de longitud a 40 N (radio del footprint 1760-2340 km con mascara de
      10 grados). Con 6 pasos separados 29 grados de longitud se cubre toda la region.
    - La RAAN de cada paso sale de la longitud en la que el subsatelite cruza 40 N:
          descendente (MA ~99-100):  lon_40N = RAAN - 96.6
          ascendente  (MA 348):      lon_40N = RAAN + 68.9
      (calculado con orbit_model.py, validado contra elevSat de FLoRaSat; ver BAND_OFFSET_DEG).
    - Cada generacion desplaza sus 6 franjas (OFFSET) para que sus pasos no coincidan con los de otra generacion.
    - Split: 4 franjas train, 1 val, 1 test; la franja de val y la de test rotan entre generaciones, asi entre las cuatro
      generaciones val y test caen en todas las regiones.

Hotspots: cada mapa (G1..G4 y el lazo cerrado CL) tiene sus propios 5 hotspots de 144 dispositivos (un hotspot necesita
>= 100), en ciudades distintas; el resto de dispositivos va entre los hotspots (tierra) o en el mar (barcos). Dentro de una generacion, train, val y test comparten centros pero no comparten ninguna posicion.
"""

# ---------------------------------------------------------------------------------------------------------------------
# Region y constantes comunes
# ---------------------------------------------------------------------------------------------------------------------
REGION = {"lon_min": -25.0, "lon_max": 150.0, "lat_min": 5.0, "lat_max": 71.0}
N_DEVICES = 1200                # dispositivos por archivo (hotspot = >= 100 dispositivos)
SPLITS = ("train", "val", "test")
SEEDS = range(10)                          # repeat = 10 en todos los .ini
ELEVATION_MASK_DEG = 10.0                  # minimumElevationTermSat (LoRaMedium.ned, default)
SIM_END_MARGIN_S = 10.0                    # segundos de simulacion despues de que el ultimo dispositivo deja de ver el satelite

# Centros de las 6 franjas (longitud a 40 N) antes del desplazamiento de cada generacion: de oeste a este
BAND_CENTERS_40N = (-12.0, 17.0, 46.0, 75.0, 104.0, 133.0)

# lon_40N - RAAN para cada direccion de paso (orbit_model.py, MA de la tabla de abajo; varia < 0.2 grados con la altitud)
BAND_OFFSET_DEG = {"descending": -96.6, "ascending": 68.9}


# ---------------------------------------------------------------------------------------------------------------------
# Generaciones (dataset de entrenamiento): altitud y direccion como en Test_SF_TP/1000_devices
# ---------------------------------------------------------------------------------------------------------------------
# band_offset: desplazamiento de las 6 franjas (grados de longitud)
# val_band / test_band: indice (0 = oeste ... 5 = este) de la franja de val y de test; las otras 4 son train
GENERATIONS = {
    1: {"alt": 600, "mean_anomaly": 99,  "direction": "descending", "band_offset": 0.0,  "val_band": 1, "test_band": 4},
    2: {"alt": 850, "mean_anomaly": 348, "direction": "ascending",  "band_offset": 7.0,  "val_band": 3, "test_band": 0},
    3: {"alt": 740, "mean_anomaly": 100, "direction": "descending", "band_offset": 14.0, "val_band": 5, "test_band": 2},
    4: {"alt": 700, "mean_anomaly": 100, "direction": "descending", "band_offset": -7.0, "val_band": 4, "test_band": 1},
}

# Lazo cerrado: tres altitudes como Robustness_closed_loop_SFTP (670 control, 850 borde, 950 fuera de rango)
CLOSED_LOOP = {
    "alts": (670, 850, 950),
    "mean_anomaly": 99,
    "direction": "descending",
    "band_offset": 4.0,
}


def raan_for_band(center_40n, direction):
    """
    Input:
        center_40n   float: longitud (grados) en la que el subsatelite debe cruzar 40 N
        direction    str: "descending" o "ascending"
    Descripcion:
        RAAN entera que pone el paso sobre esa longitud. Entera porque FLoRaSat usa int(raan) en el nombre del CSV y en
        la busqueda del mixes.
    Output:
        int en [0, 360)
    """
    raan = center_40n - BAND_OFFSET_DEG[direction]
    return int(round(raan)) % 360


def generation_raans(generation):
    """
    Input:
        generation   int: 1..4
    Descripcion:
        RAAN de las 6 franjas de la generacion y su reparto en train / val / test.
    Output:
        dict {"train": [4 int], "val": [1 int], "test": [1 int], "all": [6 int, de oeste a este]}
    """
    spec = GENERATIONS[generation]
    all_raans = []
    for center in BAND_CENTERS_40N:
        all_raans.append(raan_for_band(center + spec["band_offset"], spec["direction"]))

    train = []
    for band, raan in enumerate(all_raans):
        if band != spec["val_band"] and band != spec["test_band"]:
            train.append(raan)

    return {"train": train, "val": [all_raans[spec["val_band"]]], "test": [all_raans[spec["test_band"]]], "all": all_raans}


def closed_loop_raans():
    """
    Input:
        (ninguno)
    Descripcion:
        RAAN de los 6 pasos del lazo cerrado (todas se evaluan; no hay split).
    Output:
        lista de 6 int, de oeste a este
    """
    raans = []
    for center in BAND_CENTERS_40N:
        raans.append(raan_for_band(center + CLOSED_LOOP["band_offset"], CLOSED_LOOP["direction"]))
    return raans


# ---------------------------------------------------------------------------------------------------------------------
# Composicion de cada archivo de dispositivos (N = 1000)
# ---------------------------------------------------------------------------------------------------------------------
# Un hotspot debe tener al menos 100-120 dispositivos: 5 hotspots x 144 = 720 (60 % de N = 1200). El resto queda entre los hotspots
# (fondo en tierra) o en el mar (barcos). Sin concentraciones pequenas: con < 100 dispositivos no son hotspots.
COMPOSITION = {
    "hotspots": 0.60,           # 5 hotspots de 144 dispositivos con N = 1200 (sigma 60 km)
    "small_clusters": 0.0,      # sin concentraciones pequenas
    "ocean": 0.10,              # rutas maritimas (barcos): solo puntos en el mar
    "background": 0.30,         # fondo uniforme en tierra firme de la region (sin Africa), entre los hotspots
}
HOTSPOT_SIZE_MIN = 100          # minimo de dispositivos para que un cumulo cuente como hotspot (verify.py)
HOTSPOT_SIGMA_KM = 60.0
SMALL_CLUSTER_SIGMA_KM = 30.0
OCEAN_JITTER_KM = 25.0
MIN_SEPARATION_KM = 8.0         # entre dos dispositivos cualesquiera de los 13 archivos (como Test_SF_TP)

# Mapas de hotspots: (nombre, lat, lon, peso). Un mapa por generacion y otro para el lazo cerrado, sin ciudades repetidas.
# 5 hotspots por mapa, de oeste a este (Europa, Medio Oriente, Asia del Sur, Asia del Este / Sudeste, Japon o Corea),
# separados >= 1900 km para que el footprint pase por zonas llenas y vacias a lo largo del paso.
HOTSPOT_MAPS = {
    "G1": {
        "hotspots": [("London", 51.51, -0.13, 1.0), ("Tehran", 35.69, 51.39, 1.0), ("Delhi", 28.61, 77.21, 1.0),
                     ("Bangkok", 13.76, 100.50, 1.0), ("Tokyo", 35.68, 139.69, 1.0)],
        "small_clusters": [],
    },
    "G2": {
        "hotspots": [("Paris", 48.86, 2.35, 1.0), ("Moscow", 55.76, 37.62, 1.0), ("Riyadh", 24.71, 46.68, 1.0),
                     ("Dhaka", 23.81, 90.41, 1.0), ("Beijing", 39.90, 116.41, 1.0)],
        "small_clusters": [],
    },
    "G3": {
        "hotspots": [("Madrid", 40.42, -3.70, 1.0), ("Baghdad", 33.31, 44.36, 1.0), ("Mumbai", 19.08, 72.88, 1.0),
                     ("Chengdu", 30.57, 104.07, 1.0), ("Osaka", 34.69, 135.50, 1.0)],
        "small_clusters": [],
    },
    "G4": {
        "hotspots": [("Milan", 45.46, 9.19, 1.0), ("Dubai", 25.20, 55.27, 1.0), ("Kolkata", 22.57, 88.36, 1.0),
                     ("Hanoi", 21.03, 105.85, 1.0), ("Busan", 35.18, 129.08, 1.0)],
        "small_clusters": [],
    },
    "CL": {
        "hotspots": [("Amsterdam", 52.37, 4.90, 1.0), ("Jeddah", 21.49, 39.19, 1.0), ("Bangalore", 12.97, 77.59, 1.0),
                     ("Wuhan", 30.59, 114.31, 1.0), ("Sapporo", 43.06, 141.35, 1.0)],
        "small_clusters": [],
    },
}

# Rutas maritimas (lat, lon) comunes a todos los mapas: los barcos siguen las mismas rutas, con posiciones distintas
OCEAN_LANES = {
    "Atlantic coast":       [(36.0, -9.8), (43.5, -10.5), (48.0, -7.0)],
    "Channel - North Sea":  [(49.6, -5.0), (50.3, -0.5), (51.8, 2.5), (54.5, 4.5), (57.5, 6.5)],
    "Baltic":               [(54.6, 11.5), (55.4, 15.5), (57.0, 19.0), (59.3, 21.5)],
    "Mediterranean":        [(36.0, -4.5), (37.6, 2.0), (37.5, 11.0), (35.3, 18.0), (34.0, 25.0), (32.6, 31.0)],
    "Black Sea":            [(41.6, 29.8), (43.0, 33.0), (43.8, 37.0)],
    "Red Sea":              [(27.5, 34.0), (24.5, 36.0), (20.0, 38.5), (15.5, 41.0), (13.0, 43.0)],
    "Arabian Sea":          [(12.5, 46.0), (14.0, 53.0), (17.0, 61.0), (19.0, 68.0), (18.0, 71.5)],
    "Persian Gulf":         [(26.4, 56.6), (26.8, 52.0), (28.8, 49.6)],
    "Indian Ocean":         [(9.0, 76.0), (6.0, 81.5), (6.0, 90.0), (6.0, 95.0)],
    "Bay of Bengal":        [(13.0, 81.0), (17.0, 86.5), (20.5, 89.0)],
    "South China Sea":      [(6.0, 105.0), (10.0, 110.5), (15.0, 113.0), (19.5, 115.0), (21.5, 116.5)],
    "East China Sea":       [(24.5, 121.0), (28.5, 123.5), (32.5, 126.5), (34.2, 130.0)],
    "Sea of Japan":         [(36.5, 133.0), (39.0, 135.5), (42.0, 138.0)],
}


if __name__ == "__main__":
    print("Generaciones (RAAN de oeste a este; split):")
    for generation, spec in GENERATIONS.items():
        raans = generation_raans(generation)
        print(f"  G{generation}  alt {spec['alt']}  MA {spec['mean_anomaly']}  {spec['direction']:10s}"
              f"  todas {raans['all']}  train {raans['train']}  val {raans['val']}  test {raans['test']}")
    print(f"Lazo cerrado: alts {CLOSED_LOOP['alts']}  MA {CLOSED_LOOP['mean_anomaly']}  RAAN {closed_loop_raans()}")
