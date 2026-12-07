"""
Genera los 13 archivos de dispositivos del escenario Europa + Asia (N = design.N_DEVICES = 1200 cada uno):

    devices/EuropeAsia-1200-G<g>-<split>.ini    g = 1..4, split = train / val / test   (12 archivos, dataset)
    devices/EuropeAsia-1200-ML.ini              lazo cerrado (mapa de hotspots propio)  (1 archivo)
    devices/devices_EuropeAsia_1200.csv         todas las posiciones con su archivo y su tipo (para graficos y analisis)

Mismo formato que Test_SF_TP/devices/WorldWide-N-<split>.ini: deploymentRadius = 0 y posicion fija.

Composicion de cada archivo (tools/design.py, COMPOSITION):
    hotspots         60 %: 5 ciudades del mapa x 144 dispositivos, gaussiana de sigma 60 km, solo tierra firme
    small_clusters    0 %: (sin uso; un cumulo de < 100 dispositivos no es hotspot)
    ocean            10 %: rutas maritimas con dispersion de 25 km, solo mar (barcos)
    background       30 %: uniforme en area sobre tierra firme de la region, sin Africa (entre los hotspots)

Sin fuga entre splits: ninguna posicion se repite y dos dispositivos cualesquiera de los 13 archivos estan a >= 8 km.
Dentro de una generacion, train / val / test comparten los centros de los hotspots (misma distribucion), pero no posiciones.
Los hotspots de los splits de un mismo mapa se colocan por turnos para que ningun split acapare el centro.

Tierra / mar: poligonos de Natural Earth 1:50m (tools/data/ne_50m_land.geojson, dominio publico).

Uso:  python3 make_devices.py
"""
import csv
import json
import os
import sys

import numpy as np
from matplotlib.path import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                                        # Test_SF_TP_EuropeAsia/
sys.path.insert(0, HERE)
import design                                                       # noqa: E402

DEVICES_DIR = os.path.join(ROOT, "devices")
LAND_FILE = os.path.join(HERE, "data", "ne_50m_land.geojson")
EARTH_RADIUS_KM = 6371.0
BASE_SEED = 20261201
GRID_DEG = 0.25                                                     # celda del indice espacial para la separacion minima

SPLIT_TITLE = {"train": "TRAINING SET", "val": "VALIDATION SET", "test": "TEST SET", "ML": "INFERENCE / CLOSED-LOOP ML SET"}


# ---------------------------------------------------------------------------------------------------------------------
# Tierra firme, region y Africa
# ---------------------------------------------------------------------------------------------------------------------
def load_land_paths():
    """
    Input:
        (ninguno: lee LAND_FILE)
    Descripcion:
        Anillos exteriores de los poligonos de tierra que tocan la region (con 5 grados de margen), como Path de
        matplotlib (lon, lat). Los huecos (lagos) se ignoran: un lago cuenta como tierra.
    Output:
        lista de matplotlib.path.Path
    """
    region = design.REGION
    with open(LAND_FILE) as f:
        features = json.load(f)["features"]

    paths = []
    for feature in features:
        geometry = feature["geometry"]
        if geometry["type"] == "Polygon":
            polygons = [geometry["coordinates"]]
        else:
            polygons = geometry["coordinates"]
        for polygon in polygons:
            ring = np.array(polygon[0])
            touches_region = (ring[:, 0].max() >= region["lon_min"] - 5 and ring[:, 0].min() <= region["lon_max"] + 5
                              and ring[:, 1].max() >= region["lat_min"] - 5 and ring[:, 1].min() <= region["lat_max"] + 5)
            if touches_region:
                paths.append(Path(ring))
    return paths


def is_land(lat, lon, land_paths):
    """
    Input:
        lat, lon      float: posicion en grados
        land_paths    lista de Path (load_land_paths)
    Descripcion:
        True si el punto cae dentro de algun poligono de tierra.
    Output:
        bool
    """
    for path in land_paths:
        if path.contains_point((lon, lat)):
            return True
    return False


def in_region(lat, lon):
    """
    Input:
        lat, lon    float
    Descripcion:
        True si el punto esta dentro de la region Europa + Asia de design.REGION.
    Output:
        bool
    """
    region = design.REGION
    return region["lat_min"] <= lat <= region["lat_max"] and region["lon_min"] <= lon <= region["lon_max"]


def in_africa(lat, lon):
    """
    Input:
        lat, lon    float
    Descripcion:
        Africa aproximada. Solo se aplica a puntos en tierra: los barcos del Mediterraneo y del mar Rojo pueden estar
        cerca de la costa africana.
            - norte de Africa: lat < 37.5 y lon < 32.5
            - Egipto y Sinai: lat < 31.6 y lon < 35.0
            - Sudan, Eritrea, Etiopia: al oeste del eje del mar Rojo, de (29.5 N, 32.6 E) a (12.6 N, 43.3 E)
            - Cuerno de Africa: al sur de 12.6 N (golfo de Aden) y lon < 52 (Yemen queda al norte de 12.6 N)
    Output:
        bool
    """
    north_africa = lat < 37.5 and lon < 32.5
    egypt_sinai = lat < 31.6 and lon < 35.0

    west_of_red_sea = False
    if 12.6 <= lat <= 29.5:
        red_sea_lon = 32.6 + (29.5 - lat) * (43.3 - 32.6) / (29.5 - 12.6)
        west_of_red_sea = lon < red_sea_lon

    horn_of_africa = lat < 12.6 and lon < 52.0
    return north_africa or egypt_sinai or west_of_red_sea or horn_of_africa


# ---------------------------------------------------------------------------------------------------------------------
# Separacion minima entre todos los dispositivos (indice espacial por celdas)
# ---------------------------------------------------------------------------------------------------------------------
def distance_km(lat1, lon1, lat2, lon2):
    """
    Input:
        lat1, lon1      float
        lat2, lon2      float o arrays
    Descripcion:
        Distancia de gran circulo (haversine) en km.
    Output:
        float o array
    """
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dp = p2 - p1
    dl = np.radians(np.asarray(lon2) - lon1)
    h = np.sin(dp / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(h))


class SeparationIndex:
    """Guarda todas las posiciones aceptadas y comprueba que una nueva este a >= MIN_SEPARATION_KM de todas."""

    def __init__(self):
        self.cells = {}

    def cell(self, lat, lon):
        return int(np.floor(lat / GRID_DEG)), int(np.floor(lon / GRID_DEG))

    def is_free(self, lat, lon):
        """
        Input:
            lat, lon    float
        Descripcion:
            True si no hay ningun dispositivo aceptado a menos de MIN_SEPARATION_KM. 8 km < 0.25 grados de latitud, y
            en longitud se revisan suficientes celdas para la latitud maxima de la region (71 N).
        Output:
            bool
        """
        row, col = self.cell(lat, lon)
        for d_row in (-1, 0, 1):
            for d_col in (-2, -1, 0, 1, 2):
                for other_lat, other_lon in self.cells.get((row + d_row, col + d_col), []):
                    if distance_km(lat, lon, other_lat, other_lon) < design.MIN_SEPARATION_KM:
                        return False
        return True

    def add(self, lat, lon):
        self.cells.setdefault(self.cell(lat, lon), []).append((lat, lon))


# ---------------------------------------------------------------------------------------------------------------------
# Sorteo de posiciones
# ---------------------------------------------------------------------------------------------------------------------
def offset_position(lat, lon, north_km, east_km):
    """
    Input:
        lat, lon            float: centro en grados
        north_km, east_km   float: desplazamiento en km
    Descripcion:
        Desplaza el centro en km (aproximacion local, suficiente para decenas de km).
    Output:
        (lat, lon) en grados
    """
    new_lat = lat + np.degrees(north_km / EARTH_RADIUS_KM)
    new_lon = lon + np.degrees(east_km / (EARTH_RADIUS_KM * np.cos(np.radians(lat))))
    return new_lat, new_lon


def accept(lat, lon, must_be_land, land_paths, index):
    """
    Input:
        lat, lon        float: candidato (ya redondeado a 3 decimales, como se escribe en el .ini)
        must_be_land    bool: True para tierra firme sin Africa, False para mar
        land_paths      lista de Path
        index           SeparationIndex
    Descripcion:
        Reglas comunes a todos los tipos de dispositivo: dentro de la region, tierra o mar segun el tipo y separacion
        minima con todos los dispositivos ya aceptados.
    Output:
        bool
    """
    if not in_region(lat, lon):
        return False
    land = is_land(lat, lon, land_paths)
    if must_be_land:
        if not land or in_africa(lat, lon):
            return False
    else:
        if land:
            return False
    return index.is_free(lat, lon)


def sample_around(center_lat, center_lon, sigma_km, count, label, kind, rng, land_paths, index):
    """
    Input:
        center_lat, center_lon  float: centro del hotspot o de la concentracion
        sigma_km                float: desviacion de la gaussiana
        count                   int: dispositivos a colocar
        label, kind             str: nombre de la ciudad y tipo ("hotspot" / "small_cluster")
        rng                     numpy Generator
        land_paths, index       ver accept
    Descripcion:
        Gaussiana 2D alrededor del centro, solo tierra firme. Si no logra colocarlos todos (costa o falta de espacio),
        falla en lugar de devolver menos.
    Output:
        lista de (lat, lon, kind, label)
    """
    devices = []
    attempts = 0
    while len(devices) < count:
        attempts += 1
        if attempts > 200000:
            raise RuntimeError(f"No caben {count} dispositivos en {label} (colocados {len(devices)})")
        north_km, east_km = rng.normal(0.0, sigma_km, size=2)
        lat, lon = offset_position(center_lat, center_lon, north_km, east_km)
        lat, lon = round(lat, 3), round(lon, 3)
        if accept(lat, lon, True, land_paths, index):
            index.add(lat, lon)
            devices.append((lat, lon, kind, label))
    return devices


def lane_points(waypoints, count, rng):
    """
    Input:
        waypoints   lista de (lat, lon)
        count       int
        rng         numpy Generator
    Descripcion:
        Puntos uniformes a lo largo de la polilinea (por longitud de cada tramo).
    Output:
        lista de (lat, lon)
    """
    waypoints = np.array(waypoints)
    lengths = []
    for start, end in zip(waypoints[:-1], waypoints[1:]):
        lengths.append(distance_km(start[0], start[1], end[0], end[1]))
    lengths = np.array(lengths)

    points = []
    for _ in range(count):
        segment = rng.choice(len(lengths), p=lengths / lengths.sum())
        fraction = rng.uniform()
        start, end = waypoints[segment], waypoints[segment + 1]
        points.append(tuple(start + fraction * (end - start)))
    return points


def sample_ocean(count, rng, land_paths, index):
    """
    Input:
        count               int
        rng, land_paths, index
    Descripcion:
        Barcos sobre las rutas de design.OCEAN_LANES, repartidos segun la longitud de cada ruta, con dispersion
        gaussiana de OCEAN_JITTER_KM. Solo puntos en el mar.
    Output:
        lista de (lat, lon, "ocean", nombre de la ruta)
    """
    names = list(design.OCEAN_LANES)
    lane_lengths = []
    for name in names:
        waypoints = design.OCEAN_LANES[name]
        total = 0.0
        for start, end in zip(waypoints[:-1], waypoints[1:]):
            total += distance_km(start[0], start[1], end[0], end[1])
        lane_lengths.append(total)
    lane_lengths = np.array(lane_lengths)

    devices = []
    attempts = 0
    while len(devices) < count:
        attempts += 1
        if attempts > 500000:
            raise RuntimeError(f"No caben {count} barcos (colocados {len(devices)})")
        lane = rng.choice(len(names), p=lane_lengths / lane_lengths.sum())
        base_lat, base_lon = lane_points(design.OCEAN_LANES[names[lane]], 1, rng)[0]
        north_km, east_km = rng.normal(0.0, design.OCEAN_JITTER_KM, size=2)
        lat, lon = offset_position(base_lat, base_lon, north_km, east_km)
        lat, lon = round(lat, 3), round(lon, 3)
        if accept(lat, lon, False, land_paths, index):
            index.add(lat, lon)
            devices.append((lat, lon, "ocean", names[lane]))
    return devices


def sample_background(count, rng, land_paths, index):
    """
    Input:
        count               int
        rng, land_paths, index
    Descripcion:
        Uniforme en area sobre tierra firme de la region, sin Africa.
    Output:
        lista de (lat, lon, "background", "")
    """
    region = design.REGION
    sin_min, sin_max = np.sin(np.radians(region["lat_min"])), np.sin(np.radians(region["lat_max"]))
    devices = []
    attempts = 0
    while len(devices) < count:
        attempts += 1
        if attempts > 1000000:
            raise RuntimeError(f"No caben {count} dispositivos de fondo (colocados {len(devices)})")
        lat = np.degrees(np.arcsin(rng.uniform(sin_min, sin_max)))
        lon = rng.uniform(region["lon_min"], region["lon_max"])
        lat, lon = round(lat, 3), round(lon, 3)
        if accept(lat, lon, True, land_paths, index):
            index.add(lat, lon)
            devices.append((lat, lon, "background", ""))
    return devices


def split_counts(total, weights):
    """
    Input:
        total       int
        weights     lista de float
    Descripcion:
        Reparte total en enteros proporcionales a weights (resto por mayor parte fraccionaria).
    Output:
        lista de int que suma total
    """
    weights = np.array(weights, dtype=float)
    exact = total * weights / weights.sum()
    counts = np.floor(exact).astype(int)
    for position in np.argsort(-(exact - counts))[: total - counts.sum()]:
        counts[position] += 1
    return counts.tolist()


def sample_hotspots_interleaved(map_id, splits, rngs, land_paths, index):
    """
    Input:
        map_id              str: mapa de design.HOTSPOT_MAPS
        splits              lista de str: splits que comparten el mapa (train, val, test) o uno solo (ML)
        rngs                dict split -> numpy Generator
        land_paths, index   ver accept
    Descripcion:
        Coloca los dispositivos de los hotspots de todos los splits POR TURNOS (uno de train, uno de val, uno de test,
        ...). Como la separacion minima es global, si se generara un split completo antes que otro el primero ocuparia
        el centro y los siguientes quedarian empujados hacia afuera (hotspots mas difusos en val / test). Por turnos,
        los tres splits comparten el centro por igual y tienen la misma distribucion.
    Output:
        dict split -> lista de (lat, lon, "hotspot", ciudad)
    """
    hotspot_map = design.HOTSPOT_MAPS[map_id]
    total = split_counts(design.N_DEVICES, [design.COMPOSITION[k] for k in design.COMPOSITION])[0]
    counts = split_counts(total, [weight for _, _, _, weight in hotspot_map["hotspots"]])
    devices = {split: [] for split in splits}
    for (name, lat, lon, _), count in zip(hotspot_map["hotspots"], counts):
        for _ in range(count):
            for split in splits:
                devices[split] += sample_around(lat, lon, design.HOTSPOT_SIGMA_KM, 1, name, "hotspot", rngs[split],
                                                land_paths, index)
    return devices


def build_device_set(map_id, rng, land_paths, index, hotspot_devices):
    """
    Input:
        map_id              str: "G1".."G4" o "CL" (mapa de hotspots de design.HOTSPOT_MAPS)
        rng, land_paths, index
        hotspot_devices     lista: los dispositivos de hotspot de este archivo (sample_hotspots_interleaved)
    Descripcion:
        Un archivo completo (N_DEVICES) con la composicion de design.COMPOSITION. El orden final se mezcla para que
        terminal[i] no dependa del tipo.
    Output:
        lista de (lat, lon, kind, label) de largo N_DEVICES
    """
    hotspot_map = design.HOTSPOT_MAPS[map_id]
    kinds = list(design.COMPOSITION)
    kind_counts = dict(zip(kinds, split_counts(design.N_DEVICES, [design.COMPOSITION[k] for k in kinds])))
    if len(hotspot_devices) != kind_counts["hotspots"]:
        raise ValueError(f"{map_id}: {len(hotspot_devices)} dispositivos de hotspot, se esperaban {kind_counts['hotspots']}")

    devices = list(hotspot_devices)
    if hotspot_map["small_clusters"]:                          # sin concentraciones pequenas
        cluster_counts = split_counts(kind_counts["small_clusters"], [1.0] * len(hotspot_map["small_clusters"]))
        for (name, lat, lon), count in zip(hotspot_map["small_clusters"], cluster_counts):
            devices += sample_around(lat, lon, design.SMALL_CLUSTER_SIGMA_KM, count, name, "small_cluster", rng, land_paths, index)

    devices += sample_ocean(kind_counts["ocean"], rng, land_paths, index)
    devices += sample_background(kind_counts["background"], rng, land_paths, index)

    order = rng.permutation(len(devices))
    return [devices[i] for i in order]


# ---------------------------------------------------------------------------------------------------------------------
# Escritura
# ---------------------------------------------------------------------------------------------------------------------
def file_name(map_id, split):
    """
    Input:
        map_id  str: "G1".."G4" o "CL"
        split   str: "train" / "val" / "test" (o "ML" para el lazo cerrado)
    Descripcion:
        Nombre del archivo de dispositivos.
    Output:
        str (sin carpeta)
    """
    if map_id == "CL":
        return f"EuropeAsia-{design.N_DEVICES}-ML.ini"
    return f"EuropeAsia-{design.N_DEVICES}-{map_id}-{split}.ini"


def write_ini(path, map_id, split, devices):
    """
    Input:
        path        str: archivo de salida
        map_id      str
        split       str
        devices     lista de (lat, lon, kind, label)
    Descripcion:
        Escribe el .ini con el mismo formato que Test_SF_TP/devices (tres lineas por terminal y una en blanco).
    Output:
        (ninguno)
    """
    hotspots = ", ".join(name for name, _, _, _ in design.HOTSPOT_MAPS[map_id]["hotspots"])
    if map_id == "CL":
        scope = "closed loop (EA_670 / EA_850 / EA_950)"
    else:
        scope = f"dataset generation {map_id[1]}"
    lines = [
        "# =====================================================================",
        f"# {SPLIT_TITLE[split]} - {design.N_DEVICES} DEVICES (Europe + Asia), {scope}",
        f"# Hotspot map {map_id}: {hotspots}",
        "# Locations disjoint from every other device file of Test_SF_TP_EuropeAsia (13 files);",
        f"# min. separation between any two devices of any file: {design.MIN_SEPARATION_KM:.0f} km.",
        "# Devices can be on land or at sea (ships on shipping lanes). Generated by tools/make_devices.py.",
        f"# Requires: **.numTerminals = {design.N_DEVICES}",
        "# =====================================================================",
        "",
    ]
    for terminal, (lat, lon, kind, label) in enumerate(devices):
        comment = kind if not label else f"{kind}: {label}"
        lines.append(f"*.terminal[{terminal}].mob.deploymentRadius = 0.0")
        lines.append(f"*.terminal[{terminal}].mob.centerLatitude = {lat:.3f}")
        lines.append(f"*.terminal[{terminal}].mob.centerLongitude = {lon:.3f}   # {comment}")
        lines.append("")
    with open(path, "w") as f:
        f.write("\n".join(lines))


def main():
    os.makedirs(DEVICES_DIR, exist_ok=True)
    land_paths = load_land_paths()
    index = SeparationIndex()                       # comun a los 13 archivos: ninguna posicion se repite

    jobs = []
    for generation in design.GENERATIONS:
        for split in design.SPLITS:
            jobs.append((f"G{generation}", split))
    jobs.append(("CL", "ML"))

    rngs = {}
    for job_number, job in enumerate(jobs):
        rngs[job] = np.random.default_rng(BASE_SEED + job_number)

    # hotspots: los splits de un mismo mapa se colocan por turnos (ver sample_hotspots_interleaved)
    hotspots = {}
    for map_id in dict.fromkeys(map_id for map_id, _ in jobs):
        splits = [split for m, split in jobs if m == map_id]
        per_split = sample_hotspots_interleaved(map_id, splits, {split: rngs[(map_id, split)] for split in splits},
                                                land_paths, index)
        for split in splits:
            hotspots[(map_id, split)] = per_split[split]

    summary_rows = []
    for map_id, split in jobs:
        rng = rngs[(map_id, split)]
        devices = build_device_set(map_id, rng, land_paths, index, hotspots[(map_id, split)])
        name = file_name(map_id, split)
        write_ini(os.path.join(DEVICES_DIR, name), map_id, split, devices)
        for terminal, (lat, lon, kind, label) in enumerate(devices):
            summary_rows.append([name, map_id, split, terminal, lat, lon, kind, label])
        print(f"{name}: {len(devices)} dispositivos")

    with open(os.path.join(DEVICES_DIR, f"devices_EuropeAsia_{design.N_DEVICES}.csv"), "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["file", "map", "split", "terminal", "lat", "lon", "kind", "label"])
        writer.writerows(summary_rows)


if __name__ == "__main__":
    main()
