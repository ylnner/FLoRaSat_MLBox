"""
Mapa de las posiciones de dispositivos (N = design.N_DEVICES): un panel por mapa de hotspots (G1..G4 con train, val y
test juntos; CL = lazo cerrado) y un zoom de un hotspot. Salida: figuras/device_maps_N<N>.png (300 dpi).
Costas: bordes de los poligonos de tools/data/ne_50m_land.geojson.
"""
import json
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import design                                                                    # noqa: E402

COLORS = {"hotspot": "#c0392b", "background": "#7f8c8d", "ocean": "#2471a3"}
NAMES = {"hotspot": "Hotspot", "background": "Between hotspots (land)", "ocean": "Ship (sea)"}


def coastlines():
    """
    Input:
        (ninguno)
    Descripcion:
        Contornos de los poligonos de tierra de Natural Earth.
    Output:
        lista de arrays (n, 2) lon, lat
    """
    rings = []
    for feature in json.load(open(os.path.join(HERE, "data", "ne_50m_land.geojson")))["features"]:
        geometry = feature["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        for polygon in polygons:
            for ring in polygon:
                rings.append(np.array(ring))
    return rings


def draw(ax, rings, data, extent, size):
    """
    Input:
        ax          eje
        rings       costas
        data        DataFrame con lat, lon, kind
        extent      (lon_min, lon_max, lat_min, lat_max)
        size        tamano del marcador
    Descripcion:
        Costas y dispositivos coloreados por tipo.
    Output:
        (ninguno)
    """
    for ring in rings:
        ax.plot(ring[:, 0], ring[:, 1], color="#b3b3b3", lw=0.4)
    for kind, color in COLORS.items():
        subset = data[data.kind == kind]
        ax.scatter(subset.lon, subset.lat, s=size, c=color, linewidths=0, label=f"{NAMES[kind]}")
    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_aspect(1 / np.cos(np.radians((extent[2] + extent[3]) / 2)))
    ax.set_xlabel("Longitude (deg)")
    ax.set_ylabel("Latitude (deg)")


def main():
    data = pd.read_csv(os.path.join(ROOT, "devices", f"devices_EuropeAsia_{design.N_DEVICES}.csv"))
    rings = coastlines()
    region = (design.REGION["lon_min"], design.REGION["lon_max"], design.REGION["lat_min"], design.REGION["lat_max"])
    fig, axes = plt.subplots(3, 2, figsize=(16, 14))
    panels = [("G1", "Generation 1 (train + val + test)"), ("G2", "Generation 2 (train + val + test)"),
              ("G3", "Generation 3 (train + val + test)"), ("G4", "Generation 4 (train + val + test)"),
              ("CL", "Closed loop (EA_670 / 850 / 950)")]
    for ax, (map_id, title) in zip(axes.ravel(), panels):
        draw(ax, rings, data[data["map"] == map_id], region, 2)
        ax.set_title(title)

    name, lat, lon, _ = design.HOTSPOT_MAPS["CL"]["hotspots"][0]
    zoom = (lon - 4.5, lon + 4.5, lat - 3, lat + 3)
    draw(axes[2, 1], rings, data[data["map"] == "CL"], zoom, 10)
    size = int(((data["map"] == "CL") & (data["label"] == f"hotspot: {name}")).sum())
    axes[2, 1].set_title(f"Closed loop, zoom on one hotspot ({name}, {size} devices)")
    axes[0, 0].legend(loc="lower left", markerscale=4, fontsize=9)
    fig.suptitle(f"Device positions, Europe + Asia, N = {design.N_DEVICES} per file", fontsize=14)
    fig.tight_layout()
    out = os.path.join(ROOT, "figuras", f"device_maps_N{design.N_DEVICES}.png")
    fig.savefig(out, dpi=300)
    print(out)


if __name__ == "__main__":
    main()
