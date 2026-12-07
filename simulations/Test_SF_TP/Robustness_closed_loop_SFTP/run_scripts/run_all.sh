#!/bin/bash
# Lazo cerrado de robustez SF/TP - escenario(s): EU_850, EU_950, EU_670
# Generado por Robustez_closed_loop_SFTP/tools/make_run_scripts.py
# Requisito: la carpeta Robustez_closed_loop_SFTP/ esta dentro de $PROJECT_DIR/simulations/Test_SF_TP/
# Requisito del .ini del MLP: modelo y scaler de alpha 0.98 copiados en Test_SF_TP/mlmodels/N_1000/ (ver README.md)

# Rutas absolutas del proyecto y de INET (si mueves el proyecto, cambia solo estas dos lineas)
PROJECT_DIR=/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox
INET_DIR=/home/ylnner/Documents/omnet++/omnetpp-6.3.0/samples/inet4.5_2

# Espacio libre minimo (GB) antes de lanzar cada .ini (Coin escribe ~3 GB, los demas ~0.5-1.5 GB)
MIN_FREE_GB=10

cd "$PROJECT_DIR/simulations/Test_SF_TP/" || exit 1
pwd
if [ ! -d "Robustness_closed_loop_SFTP" ]; then
    echo "ERROR: no existe $PROJECT_DIR/simulations/Test_SF_TP/Robustness_closed_loop_SFTP"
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

run_ini () {
    local ini="$1"
    local free_gb
    free_gb=$(df -BG --output=avail . | tail -1 | tr -dc '0-9')
    if [ "$free_gb" -lt "$MIN_FREE_GB" ]; then
        echo "DETENIDO: solo quedan ${free_gb} GB libres (< $MIN_FREE_GB GB) antes de $ini"
        exit 2
    fi
    echo "====================================================="
    echo "$(date '+%F %T')  $ini   (libres: ${free_gb} GB)"
    echo "====================================================="
    opp_runall -j $JOBS opp_run -m --cmdenv-redirect-output=false -f "$ini" -u Cmdenv -c General \
    -n "$PROJECT_DIR/src:$PROJECT_DIR/simulations:$INET_DIR/src:$INET_DIR/examples:$INET_DIR/tutorials:$INET_DIR/showcases" \
    --image-path="$PROJECT_DIR/images:$INET_DIR/images" \
    -l "$PROJECT_DIR/src/florasat" \
    -l "$INET_DIR/src/INET"
    drop_empty_vectors "$(dirname "$ini")/results"
}

# Con **.vector-recording = false los .vec no tienen datos, pero OMNeT++ igual los crea con la cabecera (copia del .ini y
# declaraciones de vectores, ~0.7 MB con su .vci). Se borran SOLO si no tienen ninguna linea de datos.
drop_empty_vectors () {
    local dir="$1" removed=0 f
    [ -d "$dir" ] || return 0
    while IFS= read -r -d '' f; do
        if ! grep -q '^[0-9]' "$f"; then
            rm -f "$f" "${f%.vec}.vci"
            removed=$((removed + 1))
        fi
    done < <(find "$dir" -name '*.vec' -print0)
    echo "    .vec vacios borrados: $removed"
}

echo "########## Escenario EU_850 ##########"
# N = 1000: 7 .ini, 4400 corridas
run_ini "Robustness_closed_loop_SFTP/EU_850/N_1000/Test_MLP_Policy_SFTP_alpha.ini"
run_ini "Robustness_closed_loop_SFTP/EU_850/N_1000/Test_SF_603010_TP12_SFTP.ini"
run_ini "Robustness_closed_loop_SFTP/EU_850/N_1000/Test_SF_603010_TP13_SFTP.ini"
run_ini "Robustness_closed_loop_SFTP/EU_850/N_1000/Test_SF_603010_TP14_SFTP.ini"
run_ini "Robustness_closed_loop_SFTP/EU_850/N_1000/Test_SF_603010_TP14_SFTP_FV.ini"
run_ini "Robustness_closed_loop_SFTP/EU_850/N_1000/Test_SF_603010_TP14_SFTP_RV.ini"
run_ini "Robustness_closed_loop_SFTP/EU_850/N_1000/Test_SF_603010_TP14_SFTP_Coin.ini"

echo "Escenario EU_850 terminado: $(date '+%F %T')"

echo "########## Escenario EU_950 ##########"
# N = 1000: 7 .ini, 4400 corridas
run_ini "Robustness_closed_loop_SFTP/EU_950/N_1000/Test_MLP_Policy_SFTP_alpha.ini"
run_ini "Robustness_closed_loop_SFTP/EU_950/N_1000/Test_SF_603010_TP12_SFTP.ini"
run_ini "Robustness_closed_loop_SFTP/EU_950/N_1000/Test_SF_603010_TP13_SFTP.ini"
run_ini "Robustness_closed_loop_SFTP/EU_950/N_1000/Test_SF_603010_TP14_SFTP.ini"
run_ini "Robustness_closed_loop_SFTP/EU_950/N_1000/Test_SF_603010_TP14_SFTP_FV.ini"
run_ini "Robustness_closed_loop_SFTP/EU_950/N_1000/Test_SF_603010_TP14_SFTP_RV.ini"
run_ini "Robustness_closed_loop_SFTP/EU_950/N_1000/Test_SF_603010_TP14_SFTP_Coin.ini"

echo "Escenario EU_950 terminado: $(date '+%F %T')"

echo "########## Escenario EU_670 ##########"
# N = 1000: 7 .ini, 4400 corridas
#run_ini "Robustness_closed_loop_SFTP/EU_670/N_1000/Test_MLP_Policy_SFTP_alpha.ini"
#run_ini "Robustness_closed_loop_SFTP/EU_670/N_1000/Test_SF_603010_TP12_SFTP.ini"
#run_ini "Robustness_closed_loop_SFTP/EU_670/N_1000/Test_SF_603010_TP13_SFTP.ini"
#run_ini "Robustness_closed_loop_SFTP/EU_670/N_1000/Test_SF_603010_TP14_SFTP.ini"
#run_ini "Robustness_closed_loop_SFTP/EU_670/N_1000/Test_SF_603010_TP14_SFTP_FV.ini"
#run_ini "Robustness_closed_loop_SFTP/EU_670/N_1000/Test_SF_603010_TP14_SFTP_RV.ini"
#run_ini "Robustness_closed_loop_SFTP/EU_670/N_1000/Test_SF_603010_TP14_SFTP_Coin.ini"

echo "Escenario EU_670 terminado: $(date '+%F %T')"

echo "Todas las simulaciones de robustez SF/TP han terminado."


systemctl suspend
