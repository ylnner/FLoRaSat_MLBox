#!/bin/bash
# Europa + Asia: ejecutar desde Test_SF_TP_EuropeAsia/sh_scripts/

echo "Starting Main Scenario 1..."
./N_1200/sftp_dataset_generatio_1.sh

echo "Starting Main Scenario 2 ..."
./N_1200/sftp_dataset_generatio_2.sh

echo "Starting Main Scenario 3 ..."
./N_1200/sftp_dataset_generatio_3.sh

echo "Starting Main Scenario 4 ..."
./N_1200/sftp_dataset_generatio_4.sh

echo "All experiments finished."
