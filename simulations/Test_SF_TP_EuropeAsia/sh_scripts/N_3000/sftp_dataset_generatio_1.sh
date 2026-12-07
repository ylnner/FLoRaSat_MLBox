#!/bin/bash
# Europa + Asia, N = 3000, generacion 1: corridas train 40, val 10, test 10
# Generado por Test_SF_TP_EuropeAsia/tools/make_run_scripts.py
# Rutas absolutas del proyecto y de INET
PROJECT_DIR=/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox
INET_DIR=/home/ylnner/Documents/omnet++/omnetpp-6.3.0/samples/inet4.5_2


cd "$PROJECT_DIR/simulations/Test_SF_TP_EuropeAsia/" || exit 1
pwd

# Reemplaza /ruta/a/libtorch con tu ruta real
export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/home/ylnner/Documents/omnet++/omnetpp-6.3.0/lib:$PROJECT_DIR/src

################################################################
# Paralelizacion: JOBS procesos a la vez (opp_runall). LibTorch con 1 hilo por proceso.
export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
JOBS=12
# opp_runall pasa el comando por /bin/sh sin comillas: el ';' de -x romperia el comando.
# Por eso las exclusiones de paquetes NED van en esta variable de entorno, que OMNeT++ lee igual que -x.
export OMNETPP_NED_PACKAGE_EXCLUSIONS="inet.emulation;inet.showcases.visualizer.osg;inet.showcases.emulation;inet.clock.common;inet.clock.model;inet.visualizer.osg;inet.examples.voipstream;inet.clock.oscillator;inet.examples.emulation;inet.transportlayer.tcp_lwip;inet.applications.voipstream;inet.clock.base;inet.examples.clock;inet.transportlayer.tcp_nsc"

################################################################

echo "====================================================="
echo "Iniciando simulacion Dataset Training Generation SFTP"
echo "====================================================="

# -b 1: una corrida por proceso. Con lotes, si una corrida aborta (p. ej. 'Received frame from upper layer
# while already transmitting' en Ter_Phy_LoRaRadio) opp_runall salta las demas corridas de ese lote.
opp_runall -j $JOBS -b 1 opp_run -m --cmdenv-redirect-output=false -f "Test_SFTP_DS_Generation_1_train_N3000.ini" -u Cmdenv -c General \
-n "$PROJECT_DIR/src:$PROJECT_DIR/simulations:$INET_DIR/src:$INET_DIR/examples:$INET_DIR/tutorials:$INET_DIR/showcases" \
--image-path="$PROJECT_DIR/images:$INET_DIR/images" \
-l "$PROJECT_DIR/src/florasat" \
-l "$INET_DIR/src/INET"

echo "Todas las simulaciones han terminado."


echo "====================================================="
echo "Iniciando simulacion Dataset Testing Generation KD"
echo "====================================================="

# -b 1: una corrida por proceso. Con lotes, si una corrida aborta (p. ej. 'Received frame from upper layer
# while already transmitting' en Ter_Phy_LoRaRadio) opp_runall salta las demas corridas de ese lote.
opp_runall -j $JOBS -b 1 opp_run -m --cmdenv-redirect-output=false -f "Test_SFTP_DS_Generation_1_test_N3000.ini" -u Cmdenv -c General \
-n "$PROJECT_DIR/src:$PROJECT_DIR/simulations:$INET_DIR/src:$INET_DIR/examples:$INET_DIR/tutorials:$INET_DIR/showcases" \
--image-path="$PROJECT_DIR/images:$INET_DIR/images" \
-l "$PROJECT_DIR/src/florasat" \
-l "$INET_DIR/src/INET"

echo "Todas las simulaciones han terminado."


echo "====================================================="
echo "Iniciando simulacion Dataset Validation Generation KD"
echo "====================================================="

# -b 1: una corrida por proceso. Con lotes, si una corrida aborta (p. ej. 'Received frame from upper layer
# while already transmitting' en Ter_Phy_LoRaRadio) opp_runall salta las demas corridas de ese lote.
opp_runall -j $JOBS -b 1 opp_run -m --cmdenv-redirect-output=false -f "Test_SFTP_DS_Generation_1_val_N3000.ini" -u Cmdenv -c General \
-n "$PROJECT_DIR/src:$PROJECT_DIR/simulations:$INET_DIR/src:$INET_DIR/examples:$INET_DIR/tutorials:$INET_DIR/showcases" \
--image-path="$PROJECT_DIR/images:$INET_DIR/images" \
-l "$PROJECT_DIR/src/florasat" \
-l "$INET_DIR/src/INET"


echo "Todas las simulaciones han terminado."

# Con **.vector-recording = false los .vec no tienen datos, pero OMNeT++ igual los crea con la cabecera (copia del .ini y
# declaraciones de vectores). Se borran SOLO si no tienen ninguna linea de datos.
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

drop_empty_vectors "results/N_3000"
