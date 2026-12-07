# Analisis del piloto corto (Ntx1 vs Ntx8, G1 test raan 201): entrega por mensaje (pid), solapes y carga a lo largo del paso.
import sys, re, numpy as np, pandas as pd
sys.path.insert(0, "/home/ylnner/Documents/ClaudeSFTP/Test_SF_TP_EuropeAsia/tools")
from orbit_model import sat_ecef, elevation
P = "/home/ylnner/Documents/ClaudeSFTP/Test_SF_TP_EuropeAsia/ResultsPilotoCorto/"
files = {1: P+"Ntx1SFTP_TransmissionStatistics_test_alt_600_raan_201_seed_7.csv",
         8: P+"Ntx8_SFTP_TransmissionStatistics_test_alt_600_raan_201_seed_0.csv"}

def prep(f):
    d = pd.read_csv(f).sort_values(["srcId", "tx_start"]).reset_index(drop=True)
    d["msg"] = d.pid
    d["end"] = d.tx_start + d.tx_duration
    # solapes en el receptor: cuantas otras transmisiones se superponen (todas / mismo SF)
    s, e, sf = d.tx_start.values, d.end.values, d.loraSF.values
    order = np.argsort(s); s_o, e_o = s[order], e[order]
    started_before_end = np.searchsorted(s_o, e, side="left")
    ended_before_start = np.searchsorted(np.sort(e), s, side="right")
    d["ovl_all"] = started_before_end - ended_before_start - 1
    d["ovl_sf"] = 0
    for k in np.unique(sf):
        m = sf == k; ss = np.sort(s[m]); ee = np.sort(e[m])
        d.loc[m, "ovl_sf"] = np.searchsorted(ss, e[m], "left") - np.searchsorted(ee, s[m], "right") - 1
    return d

D = {n: prep(f) for n, f in files.items()}
for n, d in D.items():
    msg = d.groupby(["srcId", "msg"]).rcvOk.max()
    dev = d.groupby("srcId").rcvOk.max()
    print(f"Ntx{n}: mensajes {len(msg)}  entregados {msg.mean():.3f} | copias {len(d)} exito/copia {d.rcvOk.mean():.3f} | dispositivos {len(dev)} con >=1 entregado {dev.mean():.3f}"
          f" | solape mismo SF medio {d.ovl_sf.mean():.2f}")

print("\nExito por copia vs transmisiones solapadas en el mismo SF (ambas corridas juntas, por SF):")
A = pd.concat([D[1].assign(ntx=1), D[8].assign(ntx=8)])
A["ob"] = pd.cut(A.ovl_sf, [-1, 0, 1, 2, 4, 8, 100], labels=["0", "1", "2", "3-4", "5-8", ">8"])
print(A.pivot_table(index="ob", columns="loraSF", values="rcvOk", aggfunc="mean", observed=False).round(2).to_string())
print(A.pivot_table(index="ob", columns="loraSF", values="rcvOk", aggfunc="size", observed=False).to_string())

# geometria: dispositivos visibles en cada instante (G1 test, 600 km, MA 99, raan 201)
txt = open("/home/ylnner/Documents/ClaudeSFTP/Test_SF_TP_EuropeAsia/devices/EuropeAsia-2000-G1-test.ini").read()
lat = np.array([float(x) for x in re.findall(r"centerLatitude\s*=\s*([-\d.]+)", txt)])
lon = np.array([float(x) for x in re.findall(r"centerLongitude\s*=\s*([-\d.]+)", txt)])
t = np.arange(0, 1500, 1.0)
nvis = (elevation(sat_ecef(t, 600, 201, 99)[:, None, :], lat[None], lon[None]) >= 10).sum(1)
print("\nPor tramo del paso (60 s): visibles (geometria), mensajes, entregados Ntx1 vs Ntx8, ocupacion del canal")
rows = []
for a in range(0, 1500, 60):
    r = {"t": f"{a}-{a+60}", "N_vis": int(nvis[a:a+60].mean())}
    for n, d in D.items():
        first = d[d.repetition == 1]
        m = first[(first.tx_start >= a) & (first.tx_start < a + 60)][["srcId", "msg"]]
        ok = d.groupby(["srcId", "msg"]).rcvOk.max()
        r[f"msgs{n}"] = len(m)
        r[f"PDR{n}"] = ok.loc[list(map(tuple, m.values))].mean() if len(m) else np.nan
        w = d[(d.tx_start >= a) & (d.tx_start < a + 60)]
        r[f"occ{n}"] = w.tx_duration.sum() / 60            # erlangs (suma de los 3 SF)
    rows.append(r)
T = pd.DataFrame(rows); print(T[T.msgs1 + T.msgs8 > 0].round(2).to_string(index=False))
T.to_csv(P + "pilot_bins.csv", index=False)

