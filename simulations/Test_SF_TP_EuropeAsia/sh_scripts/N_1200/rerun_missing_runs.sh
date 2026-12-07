#!/bin/bash
# OBSOLETO desde ttxStart_min = 1.7s: el trafico cambio en todas las corridas; volver a correr el dataset completo.
# Relanza solo las corridas que opp_runall salto en la primera ejecucion (lotes de 4 corridas por proceso):
#   G2 train raan 71  seeds 0, 1  (corridas 30, 31)  <- la corrida 29 (raan 42 seed 9) aborto y salto el resto del lote
#   G3 train raan 128 seeds 0, 1  (corridas 10, 11)  <- la corrida 9  (raan 99 seed 9) aborto y salto el resto del lote
# Numeros de corrida verificados con opp_run -q runs. Una corrida por proceso.
# Rutas absolutas del proyecto y de INET
PROJECT_DIR=/home/ylnner/Documents/ToGitHubTemporal/FLoRaSat_MLBox
INET_DIR=/home/ylnner/Documents/omnet++/omnetpp-6.3.0/samples/inet4.5_2


cd "$PROJECT_DIR/simulations/Test_SF_TP_EuropeAsia/" || exit 1
pwd

# Reemplaza /ruta/a/libtorch con tu ruta real
export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/home/ylnner/Documents/omnet++/omnetpp-6.3.0/lib:$PROJECT_DIR/src

################################################################
export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export OMNETPP_NED_PACKAGE_EXCLUSIONS="inet.emulation;inet.showcases.visualizer.osg;inet.showcases.emulation;inet.clock.common;inet.clock.model;inet.visualizer.osg;inet.examples.voipstream;inet.clock.oscillator;inet.examples.emulation;inet.transportlayer.tcp_lwip;inet.applications.voipstream;inet.clock.base;inet.examples.clock;inet.transportlayer.tcp_nsc"

opp_run -m --cmdenv-redirect-output=false -f "Test_SFTP_DS_Generation_2_train.ini" -u Cmdenv -c General -r 30 \
  -n "$PROJECT_DIR/src:$PROJECT_DIR/simulations:$INET_DIR/src:$INET_DIR/examples:$INET_DIR/tutorials:$INET_DIR/showcases" \
  -l "$PROJECT_DIR/src/florasat" -l "$INET_DIR/src/INET" &
opp_run -m --cmdenv-redirect-output=false -f "Test_SFTP_DS_Generation_2_train.ini" -u Cmdenv -c General -r 31 \
  -n "$PROJECT_DIR/src:$PROJECT_DIR/simulations:$INET_DIR/src:$INET_DIR/examples:$INET_DIR/tutorials:$INET_DIR/showcases" \
  -l "$PROJECT_DIR/src/florasat" -l "$INET_DIR/src/INET" &
opp_run -m --cmdenv-redirect-output=false -f "Test_SFTP_DS_Generation_3_train.ini" -u Cmdenv -c General -r 10 \
  -n "$PROJECT_DIR/src:$PROJECT_DIR/simulations:$INET_DIR/src:$INET_DIR/examples:$INET_DIR/tutorials:$INET_DIR/showcases" \
  -l "$PROJECT_DIR/src/florasat" -l "$INET_DIR/src/INET" &
opp_run -m --cmdenv-redirect-output=false -f "Test_SFTP_DS_Generation_3_train.ini" -u Cmdenv -c General -r 11 \
  -n "$PROJECT_DIR/src:$PROJECT_DIR/simulations:$INET_DIR/src:$INET_DIR/examples:$INET_DIR/tutorials:$INET_DIR/showcases" \
  -l "$PROJECT_DIR/src/florasat" -l "$INET_DIR/src/INET" &
wait
echo "Corridas faltantes terminadas."
