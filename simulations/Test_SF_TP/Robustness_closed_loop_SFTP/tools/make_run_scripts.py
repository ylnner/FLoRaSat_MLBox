"""
Escribe los scripts de lanzamiento en run_scripts/ (uno por escenario + run_all.sh), con el mismo formato que
Test_SF_TP/sh_scripts_closed_loop/*.sh: cd a Test_SF_TP/, opp_runall -j JOBS, mismas librerias y exclusiones NED.

Cada .ini se lanza solo si hay espacio libre suficiente (MIN_FREE_GB); si no, el script se detiene y avisa.
Despues de cada .ini se borran los .vec / .vci SIN datos (vector-recording = false: solo tienen la cabecera).
Orden: EU_850, EU_950 y al final EU_670 (control); dentro de cada escenario, los 7 metodos.

Uso:  python3 make_run_scripts.py
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUT = os.path.join(ROOT, "run_scripts")
FOLDER_NAME = "Robustez_closed_loop_SFTP"
N = 1000

SCENARIOS = ["EU_850", "EU_950", "EU_670"]
# .ini -> corridas (10 seeds x 5 raan x 8 Ntx = 400; la moneda x 5 valores de coinOdds)
RUNS_PER_INI = {"Test_MLP_Policy_SFTP_alpha.ini": 400,
                "Test_SF_603010_TP12_SFTP.ini": 400,
                "Test_SF_603010_TP13_SFTP.ini": 400,
                "Test_SF_603010_TP14_SFTP.ini": 400,
                "Test_SF_603010_TP14_SFTP_FV.ini": 400,
                "Test_SF_603010_TP14_SFTP_RV.ini": 400,
                "Test_SF_603010_TP14_SFTP_Coin.ini": 2000}

HEADER = r'''#!/bin/bash
# Lazo cerrado de robustez SF/TP - escenario(s): {title}
# Generado por {folder}/tools/make_run_scripts.py
# Requisito: la carpeta {folder}/ esta dentro de $PROJECT_DIR/simulations/Test_SF_TP/
# Requisito del .ini del MLP: modelo y scaler de alpha 0.98 copiados en Test_SF_TP/mlmodels/N_1000/ (ver README.md)

# Rutas absolutas del proyecto y de INET (si mueves el proyecto, cambia solo estas dos lineas)
PROJECT_DIR=/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox
INET_DIR=/home/ylnner/Documents/omnet++/omnetpp-6.3.0/samples/inet4.5_2

# Espacio libre minimo (GB) antes de lanzar cada .ini (Coin escribe ~3 GB, los demas ~0.5-1.5 GB)
MIN_FREE_GB=10

cd "$PROJECT_DIR/simulations/Test_SF_TP/" || exit 1
pwd
if [ ! -d "{folder}" ]; then
    echo "ERROR: no existe $PROJECT_DIR/simulations/Test_SF_TP/{folder}"
    exit 1
fi

export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/home/ylnner/Documents/omnet++/omnetpp-6.3.0/lib:$PROJECT_DIR/src

# Paralelizacion: JOBS procesos a la vez (opp_runall). LibTorch con 1 hilo por proceso.
export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
JOBS=12
# opp_runall pasa el comando por /bin/sh sin comillas: el ';' de -x romperia el comando.
# Por eso las exclusiones de paquetes NED van en esta variable de entorno, que OMNeT++ lee igual que -x.
export OMNETPP_NED_PACKAGE_EXCLUSIONS="inet.emulation;inet.showcases.visualizer.osg;inet.showcases.emulation;inet.clock.common;inet.clock.model;inet.visualizer.osg;inet.examples.voipstream;inet.clock.oscillator;inet.examples.emulation;inet.transportlayer.tcp_lwip;inet.applications.voipstream;inet.clock.base;inet.examples.clock;inet.transportlayer.tcp_nsc"

run_ini () {{
    local ini="$1"
    local free_gb
    free_gb=$(df -BG --output=avail . | tail -1 | tr -dc '0-9')
    if [ "$free_gb" -lt "$MIN_FREE_GB" ]; then
        echo "DETENIDO: solo quedan ${{free_gb}} GB libres (< $MIN_FREE_GB GB) antes de $ini"
        exit 2
    fi
    echo "====================================================="
    echo "$(date '+%F %T')  $ini   (libres: ${{free_gb}} GB)"
    echo "====================================================="
    opp_runall -j $JOBS opp_run -m --cmdenv-redirect-output=false -f "$ini" -u Cmdenv -c General \
    -n "$PROJECT_DIR/src:$PROJECT_DIR/simulations:$INET_DIR/src:$INET_DIR/examples:$INET_DIR/tutorials:$INET_DIR/showcases" \
    --image-path="$PROJECT_DIR/images:$INET_DIR/images" \
    -l "$PROJECT_DIR/src/florasat" \
    -l "$INET_DIR/src/INET"
    drop_empty_vectors "$(dirname "$ini")/results"
}}

# Con **.vector-recording = false los .vec no tienen datos, pero OMNeT++ igual los crea con la cabecera (copia del .ini y
# declaraciones de vectores, ~0.7 MB con su .vci). Se borran SOLO si no tienen ninguna linea de datos.
drop_empty_vectors () {{
    local dir="$1" removed=0 f
    [ -d "$dir" ] || return 0
    while IFS= read -r -d '' f; do
        if ! grep -q '^[0-9]' "$f"; then
            rm -f "$f" "${{f%.vec}}.vci"
            removed=$((removed + 1))
        fi
    done < <(find "$dir" -name '*.vec' -print0)
    echo "    .vec vacios borrados: $removed"
}}

'''


def scenario_body(scenario):
    """
    Input:
        scenario   nombre del escenario (EU_850, EU_950, EU_670)
    Descripcion:
        Lineas del .sh que lanzan los 7 .ini del escenario.
    Output:
        texto del bloque
    """
    lines = [f'echo "########## Escenario {scenario} ##########"',
             f"# N = {N}: {len(RUNS_PER_INI)} .ini, {sum(RUNS_PER_INI.values())} corridas"]
    for ini in RUNS_PER_INI:
        lines.append(f'run_ini "{FOLDER_NAME}/{scenario}/N_{N}/{ini}"')
    lines.append("")
    lines.append(f'echo "Escenario {scenario} terminado: $(date \'+%F %T\')"')
    return "\n".join(lines) + "\n"


def main():
    os.makedirs(OUT, exist_ok=True)
    for scenario in SCENARIOS:
        path = os.path.join(OUT, f"run_{scenario}.sh")
        with open(path, "w") as fh:
            fh.write(HEADER.format(title=scenario, folder=FOLDER_NAME))
            fh.write(scenario_body(scenario))
        os.chmod(path, 0o755)
    path = os.path.join(OUT, "run_all.sh")
    with open(path, "w") as fh:
        fh.write(HEADER.format(title=", ".join(SCENARIOS), folder=FOLDER_NAME))
        for scenario in SCENARIOS:
            fh.write(scenario_body(scenario) + "\n")
        fh.write('echo "Todas las simulaciones de robustez SF/TP han terminado."\n')
    os.chmod(path, 0o755)
    print(f"scripts escritos en {OUT}")


if __name__ == "__main__":
    main()
