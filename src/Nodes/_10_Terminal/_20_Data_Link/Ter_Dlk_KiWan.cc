#include <omnetpp.h>
#include "inet/common/packet/Packet.h"
#include "inet/common/ModuleAccess.h"
#include "inet/common/INETDefs.h"
#include "inet/linklayer/common/MacAddressTag_m.h"
#include "inet/common/ProtocolTag_m.h"
#include "inet/common/Units.h"
#include "inet/common/packet/chunk/BytesChunk.h"
#include "inet/physicallayer/wireless/common/contract/packetlevel/IRadio.h"
#include "inet/physicallayer/wireless/common/contract/packetlevel/IRadioMedium.h"
#include "inet/linklayer/common/MacAddress_m.h"
#include "inet/physicallayer/wireless/common/base/packetlevel/PhysicalLayerDefs.h"

#include <iostream>
#include <cmath>
#include <algorithm>
#include <fstream>
#include <sstream>

#include "Ter_Dlk_KiWan.h"
#include "Global/Messages/_20_Data_Link/KiWanMacFrame_m.h"
#include "Global/Messages/_30_Network/Net_CstRoutingTag_m.h"
#include "Global/Messages/_30_Network/DDRARoutingHeader_m.h"
#include "Nodes/_10_Terminal/_40_Application/Ter_App.h"
#include "Nodes/_10_Terminal/_60_Mobility/Ter_Mob.h"
#include "Nodes/_20_Satellite/_60_Mobility/Sat_Mob_SatelliteMobility.h"
#include "Global/Utilities/libnorad/cEcef.h"

namespace mac {

Define_Module(Ter_Dlk_KiWan);

// Initialize the static global packet ID
int Ter_Dlk_KiWan::globalPacketID = 0;

Ter_Dlk_KiWan::~Ter_Dlk_KiWan() {
    cancelAndDelete(eventTransmitData);
    cancelAndDelete(eventScheduleTransmission);
    cancelAndDelete(eventTransmitWindowEnd);
    cancelAndDelete(eventStartTransmission);
    cancelAndDelete(eventStartDetection);
    cancelAndDelete(eventDetectionPeriod);
    cancelAndDelete(eventDetectionBatchEnd);
    cancelAndDelete(eventDetectionListenEnd);
}

void Ter_Dlk_KiWan::initialize(int stage) {
    Base_MacProtocol::initialize(stage);
    
    if (stage == INITSTAGE_LOCAL) {
        cModule *phy = getParentModule()->getParentModule()->getSubmodule("phy");
        if (!phy)
            throw cRuntimeError("PHY module not found! Expected submodule named 'phy'");

        // Get the radio inside PHY
        cModule *radioModule = phy->getSubmodule("radio");
        if (!radioModule)
            throw cRuntimeError("Radio submodule not found inside PHY!");

        radio = check_and_cast<IRadio *>(radioModule);
        radioModule->subscribe(IRadio::transmissionStateChangedSignal, this);

        // LoRa parameters
        LoRaSF = par("LoRaSF");
        LoRaTP = par("LoRaTP");
        LoRaCF = par("LoRaCF");
        LoRaBW = par("LoRaBW");
        LoRaCR = par("LoRaCR");

        // ACHF
        randomizeSF_TP = par("randomizeSF_TP");
        SF_min = par("SF_min");
        SF_max = par("SF_max");
        TP_min = par("TP_min");//dbm
        TP_max = par("TP_max");//dbm
        if (randomizeSF_TP){
            EV << "Previo a loadMix" <<endl;
            loadMix();
        }

        // ACHF - geometric baseline: solo cambia la TP de randomizeSF_TP (el SF sigue saliendo del mix)
        geometricTP       = par("geometricTP").boolValue();
        geometricTPMargin = par("geometricTPMargin").doubleValue();
        if (geometricTP && !randomizeSF_TP)
            throw cRuntimeError("geometricTP needs randomizeSF_TP = true (SF is drawn from the mix)");

        std::string noCloseMode = par("geometricNoClose").stdstringValue();
        if (noCloseMode != "tp_max" && noCloseMode != "cancel")
            throw cRuntimeError("geometricNoClose must be tp_max or cancel");

        if (noCloseMode == "cancel" && !geometricTP)
            throw cRuntimeError("geometricNoClose = cancel needs geometricTP = true");

        geometricCancel = geometricTP && noCloseMode == "cancel";

        if (geometricTP)
            sensitivityDbm(SF_min, LoRaBW);   // falla al inicio si el BW o el SF no tienen sensibilidad


        // Mac parameters
        ttwDuration = par("ttwDuration");
        ttwIdle = par("ttwIdle");
        ttxStart_min = par("ttxStart_min");
        ttxStart_max = par("ttxStart_max");
        ttxIdle_min = par("ttxIdle_min");
        ttxIdle_max = par("ttxIdle_max");

        Ntw = par("Ntw");
        Ntx = par("Ntx");
        
        // Satellite detection parameters
        enableSatDetect = par("enableSatDetect");
        tsdStart_min = par("tsdStart_min");
        tsdStart_max = par("tsdStart_max");
        Ndetect = par("Ndetect");
        NsdSync = par("NsdSync");
        tsyncIdle = par("tsyncIdle");
        tsdIdle = par("tsdIdle");
        satelliteDetectionProbability = par("satelliteDetectionProbability");
        minimumElevation = par("minimumElevation");

        detectInitialListen = par("detectInitialListen");
        detectSuccessExtraMin = par("detectSuccessExtraMin");
        detectSuccessExtraMax = par("detectSuccessExtraMax");
        detectMissExtra = par("detectMissExtra");

        currentTwCount = 0;
        currentTxCount = 0;
        ttxStart = 0;
        ttxIdle = 0;
        windowStartTime = 0;
        
        //ACHF
        currentTxCountML = 0;

        //ACHF -for KD
        useStopRule = par("useStopRule");
        stopTarget = par("stopTarget");
        stopGamma = par("stopGamma");
        if (useStopRule && (stopTarget <= 0 || stopTarget >= 1 || stopGamma <= 0 || stopGamma > 1))
            throw cRuntimeError("Stop rule: stopTarget must be in (0, 1) and stopGamma in (0, 1]");

        // ACHF - moneda despues del filtro del MLP
        useMLCoin  = par("useMLCoin").boolValue();
        mlCoinProb = par("mlCoinProb").doubleValue();
        mlCoinRng  = par("mlCoinRng");

        if (useMLCoin && (mlCoinProb <= 0 || mlCoinProb > 1))
            throw cRuntimeError("mlCoinProb must be in (0, 1]");




        // Initialize detection state
        currentDetectCount = 0;
        currentSyncCount = 0;
        satelliteDetected = false;
        
        // Initialize counters for statistics
        numTransmissions = 0; // Counter for repetitions sent
        numMessagesSent = 0; // Counter for messages sent
        numDetectionAttempts = 0; // Counter for detection attempts
        numSuccessfulDetections = 0; // Counter for successful detections

        const char *addressString = par("address");
        if (!strcmp(addressString, "auto")) {
            address = MacAddress::generateAutoAddress(); // assign automatic address
            par("address").setStringValue(address.str().c_str()); // change module parameter from "auto" to concrete address
        }
        else {
            address.setAddress(addressString);
        }

        txQueue = check_and_cast<queueing::IPacketQueue *>(getSubmodule("queue"));
        
        currentState = KIWAN_IDLE;

        //mlBox = check_and_cast<Transmission_Predictor*>(getSystemModule()->getSubmodule("transmissionPredictor"));
        vector_preds_BiLSTM.setName("vector_preds_BiLSTM");
        vector_preds_Transformer.setName("vector_preds_Transformer");
        vector_preds_Analytical.setName("vector_preds_Analytical");
        vector_preds_MLP.setName("vector_preds_MLP");
        vector_msgVisiblesOpp.setName("msgVisiblesOpp");

        mlBoxAvailable = par("useMLBox").boolValue();
        if( mlBoxAvailable ){
            mlBox = check_and_cast<mlbox::Transmission_Predictor *>(getSubmodule("mlBox"));
        }

        mlBoxAvailableBiLSTM = par("useMLBoxBiLSTM").boolValue();
        if(mlBoxAvailableBiLSTM){
            mlBoxBiLSTM = check_and_cast<mlbox::Transmission_Predictor_BiLSTM *>(getSubmodule("mlBoxBiLSTM"));
        }

        analyticalAvailable = par("useAnalytical").boolValue();
        if(analyticalAvailable){
            predAnalytical = check_and_cast<Transmission_Predictor_Analytical *>(getSubmodule("predAnalytical"));
        }

        mlBoxAvailableMLP = par("useMLBoxMLP").boolValue();
        if(mlBoxAvailableMLP){
            mlBoxMLP = check_and_cast<mlbox::Transmission_Predictor_MLP *>(getSubmodule("mlBoxMLP"));
        }
        mlBoxAvailableTwoBranches = par("useMLBoxTwoBranches").boolValue();
        if(mlBoxAvailableTwoBranches){
            mlBoxTwoBranches = check_and_cast<mlbox::Transmission_Predictor_TwoBranches *>(getSubmodule("mlBoxTwoBranches"));
        }
        mlBoxAvailableMLPKD = par("useMLBoxMLPKD").boolValue();
        if(mlBoxAvailableMLPKD){
            mlBoxMLPKD = check_and_cast<mlbox::Transmission_Predictor_MLP_KD *>(getSubmodule("mlBoxMLPKD"));
        }

        if (useMLCoin && !mlBoxAvailableMLPKD)
            throw cRuntimeError("useMLCoin only works with useMLBoxMLPKD");

        useCoin = par("useCoin").boolValue();

        if(useCoin){
            coindOdds = par("coinOdds").doubleValue();
        }

        mlBoxAvailableMLP_SFTP = par("useMLBoxMLP_SFTP").boolValue();
        if(mlBoxAvailableMLP_SFTP){
            if (randomizeSF_TP)
                throw cRuntimeError("useMLBoxMLP_SFTP and randomizeSF_TP do not work at the same time");

            mlBoxMLP_SFTP = check_and_cast<mlbox::Transmission_Predictor_MLP_SFTP *>(getSubmodule("mlBoxMLP_SFTP"));
        }

        mlBoxAvailableMLP_Policy_SFTP = par("useMLBoxMLP_Policy_SFTP").boolValue();
        if (mlBoxAvailableMLP_Policy_SFTP) {
            if (randomizeSF_TP || mlBoxAvailableMLP_SFTP)
                throw cRuntimeError("useMLBoxMLP_Policy and randomizeSF_TP do not work at the same time");
            policyRng = par("policyRng");
            mlBoxMLP_Policy_SFTP = check_and_cast<mlbox::Transmission_Predictor_MLP_Policy_SFTP *>(getSubmodule("mlBoxMLP_Policy_SFTP"));
        }

        // ACHF - politica con is_hotspot: mismo sorteo, n_prev, vis_idx, CSV y escalares que useMLBoxMLP_Policy_SFTP,
        // por eso activa tambien mlBoxAvailableMLP_Policy_SFTP; solo cambia el predictor (7 entradas)
        mlBoxAvailableMLP_Policy_SFTP_hotspot = par("useMLBoxMLP_Policy_SFTP_hotspot").boolValue();
        if (mlBoxAvailableMLP_Policy_SFTP_hotspot) {
            if (mlBoxAvailableMLP_Policy_SFTP)
                throw cRuntimeError("useMLBoxMLP_Policy_SFTP and useMLBoxMLP_Policy_SFTP_hotspot do not work at the same time");
            if (randomizeSF_TP || mlBoxAvailableMLP_SFTP)
                throw cRuntimeError("useMLBoxMLP_Policy_SFTP_hotspot and randomizeSF_TP do not work at the same time");

            policyRng = par("policyRng");
            mlBoxMLP_Policy_SFTP_hotspot = check_and_cast<mlbox::Transmission_Predictor_MLP_Policy_SFTP_hotspot *>(getSubmodule("mlBoxMLP_Policy_SFTP_hotspot"));
            // Se activa porquese sigue el mismo flujo, con condiciones especificas
            mlBoxAvailableMLP_Policy_SFTP = true;
        }



        // Baselines FV_k / RV_k (despues de leer todos los flags de ML)
        visBudget = par("visBudget");
        visPolicy = par("visPolicy").stdstringValue();
        visRng    = par("visRng");
        visProb   = par("visProb").doubleValue();
        if (visBudget > 0) {
            if (visPolicy != "first" && visPolicy != "random")
                throw cRuntimeError("visPolicy must be \"first\" or \"random\"");

            if (visProb <= 0 || visProb > 1)
                throw cRuntimeError("visProb must be in (0, 1]");

            // Control de seguridad para que no afecte otros case.
            bool anyOtherPolicy = useCoin || useStopRule || mlBoxAvailable || analyticalAvailable
                                || mlBoxAvailableBiLSTM || mlBoxAvailableMLP || mlBoxAvailableTwoBranches
                                || mlBoxAvailableMLPKD || mlBoxAvailableMLP_SFTP || mlBoxAvailableMLP_Policy_SFTP;

            if (anyOtherPolicy)
                throw cRuntimeError("visBudget is a no-ML baseline: disable useCoin, useStopRule and every ML box");
        }

    }
    else if (stage == INITSTAGE_LINK_LAYER) {
        this->radio->setRadioMode(IRadio::RADIO_MODE_SLEEP);
    }
}

void Ter_Dlk_KiWan::finish() {
    recordScalar("transmittedRepetitions", this->numTransmissions);
    recordScalar("transmittedMessages", this->numMessagesSent); // Record unique messages sent
    recordScalar("detectionAttempts", this->numDetectionAttempts);
    recordScalar("successfulDetections", this->numSuccessfulDetections);

    recordScalar("numTransmissionsApproved", this->numTransmissionsApproved);

    // ACHF KD
    if (mlBoxAvailableMLPKD) {
        recordScalar("numSkippedByStopRule", this->numSkippedByStopRule);
        recordScalar("sumApprovedProb", this->sumApprovedProb);
        recordScalar("numSkippedByMLCoin", this->numSkippedByMLCoin);
    }
    recordScalar("oppBelowMask", this->numOppBelowMask);
    recordScalar("mlApprovedBelowMask", this->numMLApprovedBelowMask);

    if (mlBoxAvailableMLP_SFTP)
        recordScalar("numSkippedByMinProbability", this->numSkippedByMinProbability);

    if(mlBoxAvailableMLP_Policy_SFTP){
        recordScalar("numPolicyNoTx", this->numPolicyNoTx);
        recordScalar("numPolicyRepeats", this->numPolicyRepeats);
    }
    if (visBudget > 0)
        recordScalar("visUnderBudget", this->numVisUnderBudget);

    if (geometricTP) {
        recordScalar("numGeometricTPChanged", this->numGeometricTPChanged);
        recordScalar("numGeometricNoClose", this->numGeometricNoClose);
        recordScalar("numGeometricNoCloseTx", this->numGeometricNoCloseTx);
        recordScalar("numGeometricCancelled", this->numGeometricCancelled);
    }
    //recordScalar("numTransmissionsApprovedTransformer", this->numTransmissionsApprovedTransformer);
    //recordScalar("numTransmissionsApprovedBiLSTM", this->numTransmissionsApprovedBiLSTM);

}

void Ter_Dlk_KiWan::handleSelfMessage(cMessage *msg) {
    // Handle EndDetectionPeriod message
    if (strcmp(msg->getName(), "EndDetectionPeriod") == 0) {
        this->radio->setRadioMode(IRadio::RADIO_MODE_SLEEP);
        delete msg;
        return;
    }

    if (debugOutput) {
        std::cout << "Node " << address << " at time " << simTime() << ": handling self message: " << msg->getName() << endl;
        std::cout << "Current State: " << currentState << endl;
    }
    
    // Handle eventStartTransmission in any state - it's the periodic window trigger
    if (msg == this->eventStartTransmission) {
        startTransmissionWindow();
        return;
    }
    
    // Handle eventTransmitWindowEnd in any state - ensures cleanup happens even if
    // detection failed and state returned to IDLE before the window end fired
    if (msg == this->eventTransmitWindowEnd) {
        handleTransmitWindowEnd();
        return;
    }
    
    switch(currentState) {
        case KIWAN_IDLE:
            if (msg == this->eventScheduleTransmission) {
                scheduleTransmission();
            }
            break;
        
        case KIWAN_DETECT:
            if (msg == this->eventStartDetection) {
                startDetectionBatch();
            }
            else if (msg == this->eventDetectionPeriod) {
                performDetection();
            }
            else if (msg == this->eventDetectionListenEnd) {
                handleDetectionListenEnd();
            }
            else if (msg == this->eventDetectionBatchEnd) {
                handleDetectionBatchEnd();
            }
            break;
            
        case KIWAN_TRANSMIT:
            if (msg == this->eventTransmitData) {
                sendData();
            }
            break;
    }
}

void Ter_Dlk_KiWan::handleUpperMessage(cMessage *msg) {
    auto pkt = check_and_cast<Packet *>(msg);
    pkt->addTagIfAbsent<PacketProtocolTag>()->setProtocol(&Protocol::apskPhy);
    
    auto pktEncap = encapsulate(pkt);

    this->txQueue->enqueuePacket(pktEncap);
    
    // If idle, start transmission procedure immediately
    if (currentState == KIWAN_IDLE) {
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": received data while idle, starting transmission immediately" << endl;
        }
        scheduleTransmission();
    }
}


void Ter_Dlk_KiWan::handleLowerMessage(cMessage *msg) {
    // for the moment, no messages from satellite
}

void Ter_Dlk_KiWan::scheduleTransmission() {
    // If a transmission is already in progress (currentTxFrame exists or window events are scheduled),
    // do nothing - the new packet will be handled after the current transmission completes
    if (currentTxFrame != nullptr || eventStartTransmission->isScheduled()) {
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() 
                    << ": transmission already in progress, new packet will wait in queue" << endl;
        }
        return;
    }
    
    if (this->txQueue->getNumPackets() > 0) {
        // Start transmission procedure - windows are managed from IDLE state
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": starting transmission procedure with " << Ntw << " windows" << endl;
        }
        // Stay in IDLE state - window management happens here
        this->currentState = KIWAN_IDLE;
        currentTwCount = 0;
        
        // Get the packet to transmit from the queue
        this->popTxQueue();
        
        // Schedule the first transmission window immediately
        EV << "before first scheduleAt"<<endl;
        scheduleAt(simTime(), this->eventStartTransmission);
    } else {
        // No data to send, remain idle
        this->currentState = KIWAN_IDLE;
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": has no data to send, waiting for new data" << endl;
        }
    }
}

void Ter_Dlk_KiWan::startTransmissionWindow() {
    // This is called from IDLE state to start a new transmission window
    // A transmission window contains: satellite detection (if enabled) + data transmission
    // Windows are periodic: each window starts at a fixed interval (ttwDuration + ttwIdle) from the previous
    
    // Cancel any pending events from previous window
    cancelEvent(this->eventTransmitWindowEnd);
    cancelEvent(this->eventTransmitData);
    cancelEvent(this->eventStartDetection);
    cancelEvent(this->eventDetectionPeriod);
    cancelEvent(this->eventDetectionBatchEnd);
    
    if (currentTwCount < Ntw) {
        // Check if we have a frame to transmit
        if (!currentTxFrame) {
            if (debugOutput) {
                std::cout << "Node " << address << " at time " << simTime() << ": has no current frame, ending transmission procedure" << endl;
            }
            currentState = KIWAN_IDLE;
            checkForWaitingData();
            return;
        }
        
        // Count the message as sent at the beginning of the first transmission window
        if (currentTwCount == 0) {
            msgVisibleOpp = 0;
            msgPolicyTx   = 0;     // n_prev = 0 al empezar cada mensaje
            visSentInMsg  = 0;     // FV/RV: new message, no copy sended
            numMessagesSent++;
            // ACHF - KD
            cumMissProb = 1.0;   // stop rule: new message, nothing sent yet
        }
        
        currentTwCount++;
        
        // Record window start time for periodic scheduling
        windowStartTime = simTime();
        
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": starting transmission window #" << currentTwCount << " of " << Ntw << endl;
        }
        
        // Schedule the next transmission window at fixed interval from this window's start
        // This makes windows periodic regardless of what happens during the window
        if (currentTwCount < Ntw) {
            simtime_t nextWindowTime = windowStartTime + ttwDuration + ttwIdle;
            if (debugOutput) {
                std::cout << "Node " << address << " at time " << simTime() << ": scheduling next window #" << (currentTwCount + 1) 
                        << " at time " << nextWindowTime << " (period = " << (ttwDuration + ttwIdle) << "s)" << endl;
            }
            scheduleAt(nextWindowTime, this->eventStartTransmission);
        }
        
        // Schedule the end of this transmission window (for cleanup)
        scheduleAt(windowStartTime + ttwDuration, this->eventTransmitWindowEnd);
        
        // Reset transmission counter for this window
        currentTxCount = 0;
        currentTxCountML = 0;

        // Check if satellite detection is enabled for this window
        if (enableSatDetect) {
            // Start satellite detection phase for this window
            if (debugOutput) {
                std::cout << "Node " << address << " at time " << simTime() << ": starting satellite detection for window #" << currentTwCount << endl;
            }
            startDetection();
        } else {
            // Skip detection, go directly to transmissions in this window
            if (debugOutput) {
                std::cout << "Node " << address << " at time " << simTime() << ": starting transmissions in window #" << currentTwCount << " (no detection)" << endl;
            }
            currentState = KIWAN_TRANSMIT;
            startTransmissionsInWindow();
        }
    } else {
        // All transmission windows completed - delete the frame
        this->deleteCurrentTxFrame();
        
        // Check if more data is waiting
        checkForWaitingData();
    }
}

void Ter_Dlk_KiWan::handleTransmitWindowEnd() {
    if (debugOutput) {
        std::cout << "Node " << address << " at time " << simTime() << ": transmission window #" << currentTwCount << " ended (ttwDuration reached)" << endl;
    }
    
    // Cancel any pending transmission events for this window
    cancelEvent(this->eventTransmitData);
    
    // Return to IDLE state
    currentState = KIWAN_IDLE;
    
    // If this was the last window, do cleanup and check for more data
    // (next window is not scheduled for the last window)
    if (currentTwCount >= Ntw) {
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": all " << Ntw << " transmission windows completed" << endl;
        }

        // FV/RV: el mensaje tenia al menos min(k, visibles) slots disponibles y se enviaron menos copias.
        // En FV debe ser siempre 0; en RV cuenta los mensajes que la moneda dejó con menos de min(k, visibles) copias
        if (visBudget > 0 && visSentInMsg < std::min(visBudget, msgVisibleOpp))
            numVisUnderBudget++;

        vector_msgVisiblesOpp.record(msgVisibleOpp);

        this->deleteCurrentTxFrame();
        checkForWaitingData();

        // ACHF
        // No more data to transmit, inform to the app that al Ntw are donde
        //sendUplink = new cMessage("sendMeasurements");
        cMessage *macDoneMsg = new cMessage("MacRepetitionsDone");
        send(macDoneMsg, "upperLayerOut");
    }
    // Otherwise, next window is already scheduled from startTransmissionWindow
}

void Ter_Dlk_KiWan::startTransmissionsInWindow() {
    // This is called after detection succeeds or when detection is disabled
    // We are now in KIWAN_TRANSMIT state
    // Note: Window end (eventTransmitWindowEnd) is already scheduled from startTransmissionWindow
    
    // Reset transmission counter for this window
    currentTxCount = 0;
    currentTxCountML = 0;
    
    // Schedule the first transmission after ttxStart delay randomly within ttxStart_min and ttxStart_max
    ttxStart = uniform(ttxStart_min, ttxStart_max);
    if (debugOutput) {
        std::cout << "Node " << address << " at time " << simTime() << ": scheduling first transmission in window #" << currentTwCount 
                << " after " << ttxStart << " seconds" << endl;
    }

    scheduleAt(simTime() + ttxStart, this->eventTransmitData);
}

void Ter_Dlk_KiWan::checkForWaitingData() {
    this->currentState = KIWAN_IDLE;
    if (this->txQueue->getNumPackets() > 0) {
        // More data waiting, start a new transmission procedure
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": has more data waiting after transmission, starting new procedure" << endl;
        }
        currentTwCount = 0;
        scheduleAt(simTime(), this->eventScheduleTransmission);
    } else {
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": has no more data, returning to IDLE" << endl;
        }
    }
}

double Ter_Dlk_KiWan::computeReceptionPower(int lora_TP_dbm) {

    EV << "Transmission_Predictor_Analytical::computeReceptionPower" <<endl;

    Ter_Mob* ter_mob = check_and_cast<Ter_Mob*>(getParentModule()->getParentModule()->getSubmodule("mob"));
    satellite::Sat *sat  = check_and_cast<satellite::Sat *>(getSystemModule()->getSubmodule("satellite", 0));

    Sat_Mob_SatelliteMobility_Standalone* sat_mob = check_and_cast<Sat_Mob_SatelliteMobility_Standalone*>(sat->getSubmodule("mobility"));


    double distance = sat_mob->getDistance(ter_mob->getLatitude(), ter_mob->getLongitude(), 0);
    distance = distance * 1000; // Pasar de km a metros
    EV << "distance: " << distance << endl;


    medium::LoRaMedium *radioMedium = check_and_cast<medium::LoRaMedium*>(getSystemModule()->getSubmodule("radioMedium"));
    mps propagationSpeed = radioMedium->getPropagation()->getPropagationSpeed();
    EV << "propagationSpeed: " << propagationSpeed << endl;

    auto myRadio = ter_mob->getParentModule()->getSubmodule("phy")->getSubmodule("radio");

    double transmitterAntennaGain = 1.0;

    double receiverAntennaGainDb = sat->getSubmodule("phyDSL")->getSubmodule("radio")->getSubmodule("antenna")->par("gain").doubleValue();
    EV << "receiverAntennaGainDb: " << receiverAntennaGainDb << endl;

    double receiverAntennaGain = math::dB2fraction(receiverAntennaGainDb);
    EV << "receiverAntennaGainDb: " << receiverAntennaGain << endl;

    inet::Hz centerFrequency = inet::Hz(myRadio->par("centerFrequency").doubleValue());
    EV << "centerFrequency: " << centerFrequency << endl;

    //int loraTP = ter_mob->getParentModule()->getSubmodule("dlk")->getSubmodule("mac")->par("LoRaTP").doubleValue();
    int loraTP = lora_TP_dbm;
    EV << "loraTP: " << loraTP << endl;

    //loraTag->setPower(W(math::dBmW2mW(loRaTP)));

    inet::W transmissionPower = mW(math::dBmW2mW(loraTP));
    EV << "transmissionPower: " << transmissionPower << endl;

    double pathLoss = radioMedium->getPathLoss()->computePathLoss(propagationSpeed, centerFrequency, m(distance));
    EV << "pathLoss: " << pathLoss << endl;

    double obstacleLoss = 1.0; // Línea de vista directa al espacio (LOS)
    inet::W estimatedRxPower = transmissionPower * std::min(1.0, transmitterAntennaGain * receiverAntennaGain * pathLoss * obstacleLoss);
    EV << "estimatedRxPower: " << estimatedRxPower << endl;

    return math::mW2dBmW(double(estimatedRxPower.get()*1000));;

}

double Ter_Dlk_KiWan::computeReceptionPower() {

    EV << "Transmission_Predictor_Analytical::computeReceptionPower" <<endl;

    Ter_Mob* ter_mob = check_and_cast<Ter_Mob*>(getParentModule()->getParentModule()->getSubmodule("mob"));
    satellite::Sat *sat  = check_and_cast<satellite::Sat *>(getSystemModule()->getSubmodule("satellite", 0));

    Sat_Mob_SatelliteMobility_Standalone* sat_mob = check_and_cast<Sat_Mob_SatelliteMobility_Standalone*>(sat->getSubmodule("mobility"));


    double distance = sat_mob->getDistance(ter_mob->getLatitude(), ter_mob->getLongitude(), 0);
    distance = distance * 1000; // Pasar de km a metros
    EV << "distance: " << distance << endl;


    medium::LoRaMedium *radioMedium = check_and_cast<medium::LoRaMedium*>(getSystemModule()->getSubmodule("radioMedium"));
    mps propagationSpeed = radioMedium->getPropagation()->getPropagationSpeed();
    EV << "propagationSpeed: " << propagationSpeed << endl;

    auto myRadio = ter_mob->getParentModule()->getSubmodule("phy")->getSubmodule("radio");

    double transmitterAntennaGain = 1.0;

    double receiverAntennaGainDb = sat->getSubmodule("phyDSL")->getSubmodule("radio")->getSubmodule("antenna")->par("gain").doubleValue();
    EV << "receiverAntennaGainDb: " << receiverAntennaGainDb << endl;

    double receiverAntennaGain = math::dB2fraction(receiverAntennaGainDb);
    EV << "receiverAntennaGainDb: " << receiverAntennaGain << endl;

    inet::Hz centerFrequency = inet::Hz(myRadio->par("centerFrequency").doubleValue());
    EV << "centerFrequency: " << centerFrequency << endl;

    int loraTP = ter_mob->getParentModule()->getSubmodule("dlk")->getSubmodule("mac")->par("LoRaTP").doubleValue();
    EV << "loraTP: " << loraTP << endl;

    //loraTag->setPower(W(math::dBmW2mW(loRaTP)));

    inet::W transmissionPower = mW(math::dBmW2mW(loraTP));
    EV << "transmissionPower: " << transmissionPower << endl;

    double pathLoss = radioMedium->getPathLoss()->computePathLoss(propagationSpeed, centerFrequency, m(distance));
    EV << "pathLoss: " << pathLoss << endl;

    double obstacleLoss = 1.0; // Línea de vista directa al espacio (LOS)
    inet::W estimatedRxPower = transmissionPower * std::min(1.0, transmitterAntennaGain * receiverAntennaGain * pathLoss * obstacleLoss);
    EV << "estimatedRxPower: " << estimatedRxPower << endl;

    return math::mW2dBmW(double(estimatedRxPower.get()*1000));;

}

Ter_Dlk_KiWan::ML_SFTP_Input Ter_Dlk_KiWan::calculate_ML_SFTP_inputs() {
    satellite::Sat *sat = check_and_cast<satellite::Sat *>(getSystemModule()->getSubmodule("satellite", 0));
    Ter *ter            = check_and_cast<Ter *>(getParentModule()->getParentModule());
    ML_SFTP_Input in;

    in.latDev  = ter->getLatitude();
    in.longDev = ter->getLongitude();
    in.elevSat = sat->getElevation(*ter);



    // Doppler: el mismo calculo que hoy esta en sendData (posicion ECEF, velocidad del satelite, f_rx = f_tx (c + v_r) / c)
    Hz originalFreq = Hz(ter->getSubmodule("app")->par("initialLoRaCF").doubleValue());
    Ter_Mob *ter_mob = check_and_cast<Ter_Mob *>(ter->getSubmodule("mob"));
    Ter_Mob *transmitterTerMobility  = dynamic_cast<mobility::Ter_Mob *>(ter_mob);
    Sat_Mob_SatelliteMobility_Standalone *receiverSatMobility = dynamic_cast<mobility::Sat_Mob_SatelliteMobility_Standalone *>(getSystemModule()->getSubmodule("satellite", 0)->getSubmodule("mobility"));//(receiverMobility);

    double terminalLatDeg = transmitterTerMobility->getLatitude();
    double terminalLonDeg = transmitterTerMobility->getLongitude();
    double terminalAltKm  = transmitterTerMobility->getCurrentPosition().z / 1000.0; // m -> km
    double satelliteLatDeg = receiverSatMobility->getLatitude();
    double satelliteLonDeg = receiverSatMobility->getLongitude();
    double satelliteAltKm  = receiverSatMobility->getAltitude();

    cEcef terminalEcef(terminalLatDeg, terminalLonDeg, terminalAltKm);
    cEcef satelliteEcef(satelliteLatDeg, satelliteLonDeg, satelliteAltKm);
    // Use real ECEF velocity from satellite mobility (m/s)
    Coord rxVel;

    if (receiverSatMobility) {
        //EV_DETAIL << "Satellite real velocity (m/s): " << satMobility->getRealVelocity() << endl;
        EV_DETAIL << "Satellite real velocity (m/s): " << receiverSatMobility->getCurrentVelocityEcef() << endl;
        //rxVel = satMobility->getCurrentVelocityEcef();
        rxVel = receiverSatMobility->getCurrentVelocityEcef();
    }else{
        EV_WARN << "No mobility module found for receiverSatMobility" << endl;
    }

    // Relative position vector in ECEF (km)
    Coord relativePos(
        satelliteEcef.getX() - terminalEcef.getX(),
        satelliteEcef.getY() - terminalEcef.getY(),
        satelliteEcef.getZ() - terminalEcef.getZ()
    );


    double distance = relativePos.length();
    EV_DETAIL << "computeDopplerFrequency: relative position (km): " << relativePos << ", distance: " << distance << " km" << endl;

    // Convert rxVel from m/s to km/s for consistency with relativePos (km)
    Coord rxVelKmPerS = rxVel / 1000.0;

    double relativeVelAlongLOS = (relativePos.x * rxVelKmPerS.x +
                                  relativePos.y * rxVelKmPerS.y +
                                  relativePos.z * rxVelKmPerS.z) / distance;
    // Positive radial velocity => satellite is approaching terminal
    double radialVelocity = -relativeVelAlongLOS; // km/s

    // Doppler: f_rx = f_tx * (c + v_r) / c
    double c = 299792.458; // km/s
    double dopplerShiftedFreqValue = originalFreq.get() * (c + radialVelocity) / c;
    double dopplerShift = dopplerShiftedFreqValue - originalFreq.get();
    EV_INFO << "calculate DopplerShift: " << dopplerShift <<endl;
    EV_INFO << "computeDopplerFrequency: original=" << originalFreq
            << ", radial_vel=" << radialVelocity
            << " km/s, shifted=" << dopplerShiftedFreqValue / 1e6
            << " MHz (shift=" << dopplerShift / 1e6 << " MHz)" << endl;

    in.dopplerShif = (Hz(dopplerShift).get());
    in.alt = ((getSystemModule()->getSubmodule("satellite", 0)->getSubmodule("NoradModule"))->par("altitude").doubleValue());
    in.raan = ((getSystemModule()->getSubmodule("satellite", 0)->getSubmodule("NoradModule"))->par("raan").doubleValue());

    return in;
}

void Ter_Dlk_KiWan::sendData() {
    if (currentTxCount < Ntx) {
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": sending transmission #" << (currentTxCount + 1) 
                    << " in window #" << currentTwCount << endl;
        }
        EV << "Node " << address << " at time " << simTime() << ": sending transmission #" << (currentTxCount + 1)
                << " in window #" << currentTwCount << endl;
        
        EV << "Ter_Dlk_KiWan::sendData" <<endl;
        EV << "time_1= " << simTime().dbl() <<endl;

        this->radio->setRadioMode(IRadio::RADIO_MODE_TRANSMITTER);

        // Create a new packet for this transmission instead of duplicating
        // to avoid INET packet chunk representation issues
        auto frameCopy = new Packet(currentTxFrame->getName());
        
        // Get the original frame to copy its data
        const auto& origFrame = currentTxFrame->peekAtFront<KiWanFrame>();
        auto newFrame = makeShared<KiWanFrame>(*origFrame);
        
        // Update the transmission-specific fields
        int repetitionNumber = ((currentTwCount - 1) * Ntx) + (currentTxCount + 1);
        EV << "repetitionNumber: " << repetitionNumber <<endl;
        newFrame->setRepetition(repetitionNumber);

        //ACHF
        int repetitionNumberML = ((currentTwCount - 1) * Ntx) + (currentTxCountML + 1);
        EV << "repetitionNumberML: " << repetitionNumberML <<endl;
        newFrame->setRepetitionML(repetitionNumberML);

        // ACHF - Used to automatic selection fo SF/TP with ML Model
        int chosenCombo = -1;
        double chosenProb = -1;
        ML_SFTP_Input sftp_in = calculate_ML_SFTP_inputs();
        if(mlBoxAvailableMLP_SFTP){
            if(sftp_in.elevSat >=10){
                // Mismo orden que scaler.json["inputs"]
                std::vector<double> x = {sftp_in.dopplerShif, sftp_in.elevSat, sftp_in.latDev, sftp_in.longDev, sftp_in.alt, sftp_in.raan};
                std::vector<double> probs = mlBoxMLP_SFTP->predict(mlBoxMLP_SFTP->scaleFeatures(x));
                chosenCombo = mlBoxMLP_SFTP->chooseCombo(probs);
                if (chosenCombo >= 0)
                    chosenProb = probs[chosenCombo];
                else
                    numSkippedByMinProbability++;
            }

            if (chosenCombo >= 0) { // Transmit
                int sf = mlbox::Transmission_Predictor_MLP_SFTP::comboSF(chosenCombo);
                int tp = mlbox::Transmission_Predictor_MLP_SFTP::comboTP(chosenCombo);
                newFrame->setLoRaSF(sf);
                newFrame->setLoRaTP(mW(math::dBmW2mW(tp)).get());

                EV << "MLP SF/TP: combo " << chosenCombo << " -> SF" << sf << " TP" << tp << " dBm, P = " << chosenProb << endl;
            }
        }

        if (mlBoxAvailableMLP_Policy_SFTP && sftp_in.elevSat >= 10) {
            // msgVisibleOpp = oportunidades visibles ANTERIORES de este mensaje = vis_idx del entrenamiento
            // (se reinicia con cada mensaje y se incrementa al final de sendData, despues de esta decision)
            double visIdx = msgVisibleOpp;

            double nPrev ;
            // n_prev = transmisiones ANTERIORES de este mensaje (se actualiza despues de sendDown, abajo)
            // Se verifica que no sea la version hotspot para usar el submodulo correcta
            if (mlBoxAvailableMLP_Policy_SFTP_hotspot)
                nPrev = mlBoxMLP_Policy_SFTP_hotspot->capNPrev(msgPolicyTx);
            else
                nPrev = mlBoxMLP_Policy_SFTP->capNPrev(msgPolicyTx);

            //double nPrev  = mlBoxMLP_Policy_SFTP->capNPrev(msgPolicyTx);

            //std::vector<double> x = {sftp_in.dopplerShif, sftp_in.elevSat, sftp_in.latDev, sftp_in.longDev,
            //                         sftp_in.alt, visIdx, nPrev};

            std::vector<double> x = {sftp_in.dopplerShif, sftp_in.elevSat, sftp_in.latDev, sftp_in.longDev, visIdx, nPrev};
            // el caso q sea el modelo hotspot insertar is_hotspot despues de longDev (posicion 4)
            if (mlBoxAvailableMLP_Policy_SFTP_hotspot)
                x.insert(x.begin() + 4, (double) mlBoxMLP_Policy_SFTP_hotspot->getIsHotspot());

            EV << "visIdx: " << visIdx <<endl;
            EV << "nPrev: " << nPrev <<endl;

            //std::vector<double> probs = mlBoxMLP_Policy_SFTP->predict(mlBoxMLP_Policy_SFTP->scaleFeatures(x));

            std::vector<double> probs;
            if(mlBoxAvailableMLP_Policy_SFTP_hotspot)
                probs = mlBoxMLP_Policy_SFTP_hotspot->predict(mlBoxMLP_Policy_SFTP_hotspot->scaleFeatures(x));
            else
                probs = mlBoxMLP_Policy_SFTP->predict(mlBoxMLP_Policy_SFTP->scaleFeatures(x));

            // RNG propio: el sorteo no consume numeros del RNG 0 (trafico, posiciones), asi el trafico es
            // identico al de las otras politicas. Se sortea SIEMPRE que hay visibilidad.
            // Genera numero aleatorio uniformemente distribuido[0, 1)
            double u = uniform(0, 1, policyRng);
            EV << "u: " << u <<endl;

            //int action = mlBoxMLP_Policy_SFTP->sampleAction(probs, u);
            int action;
            if (mlBoxAvailableMLP_Policy_SFTP_hotspot)
                action = mlBoxMLP_Policy_SFTP_hotspot->sampleAction(probs, u);
            else
                action = mlBoxMLP_Policy_SFTP->sampleAction(probs, u);


            if (action != mlbox::Transmission_Predictor_MLP_Policy_SFTP::NO_TX) {
                chosenCombo = action;
                chosenProb  = probs[action];
                int sf = mlbox::Transmission_Predictor_MLP_Policy_SFTP::comboSF(action);
                int tp = mlbox::Transmission_Predictor_MLP_Policy_SFTP::comboTP(action);
                newFrame->setLoRaSF(sf);
                newFrame->setLoRaTP(mW(math::dBmW2mW(tp)).get());
                EV << "MLP policy SFTP: vis_idx " << visIdx << " -> SF" << sf << " TP" << tp << " (p = " << chosenProb << ")" << " n_prev " << nPrev << endl;
            } else {
                numPolicyNoTx++;
                EV << "MLP policy SFTP: vis_idx " << visIdx << " -> NO_TX (p = " << probs[action] << ")" << " n_prev " << nPrev << endl;
            }
        }
        //END ACHF

        /// ACHF - Used to generate SF/TP Randomized follwing a distribucion,

        double propensity = -1;
        bool geometricNoCloseNow = false; // ACHF - ni TP14 cierra el enlace
        if(randomizeSF_TP){
            int current_SF;
            int current_TP;

            bool applyGeometric = geometricTP && sftp_in.elevSat >= 10;

            if(useMixFile){
                double qSF, qTP;
                current_SF = SF_min + drawWeighted(pSF, qSF);
                current_TP = TP_min + drawWeighted(pTP, qTP);
                propensity = qSF * qTP;

                if(applyGeometric){
                    // la TP la fija la geometry, no el sorteo
                    propensity = qSF;
                }

            }else{
                propensity = 1.0 / ((SF_max - SF_min + 1) * (TP_max - TP_min + 1));
                current_SF = intuniform(SF_min, SF_max);
                current_TP = intuniform(TP_min, TP_max);

                if (applyGeometric)
                    propensity = 1.0 / (SF_max - SF_min + 1);
            }
            // ACHF - geometric baseline. El sorteo de TP de arriba se hace igual: consume los mismos numeros del rng
            // de esta forma el SF y las decisiones de FV/RV (visRng = 1) de cada copia son las mismas que con TP fija
            // y la comparacion con FV/RV TP14 es pareada (solo cambia la TP).
            if (applyGeometric) {
                int geometric_TP = geometricMinTP(current_SF);
                if(geometric_TP < 0){// ningun TP cierra el enlace
                    geometricNoCloseNow = true;
                    geometric_TP = TP_max; // se envia con TP_max
                }

                if (geometric_TP != current_TP)
                    numGeometricTPChanged++;

                EV << "previos current_TP: "<< current_TP <<endl;
                EV << "geometric_TP: "<< geometric_TP <<endl;
                current_TP = geometric_TP;
            }

            EV <<"current_SF: "<< current_SF<<endl;
            EV <<"current_TP: " << current_TP <<endl;
            // Setear nuevamente el TP y SF
            newFrame->setLoRaSF(current_SF);
            newFrame->setLoRaTP(mW(math::dBmW2mW(current_TP)).get());
        }
        /// ACHF - END.

        newFrame->setSentAt(simTime().dbl());
        
        // Insert the frame
        frameCopy->insertAtFront(newFrame);
        
        // Copy the payload (everything after the frame)
        auto payloadLength = currentTxFrame->getDataLength() - origFrame->getChunkLength();
        if (payloadLength > b(0)) {
            auto payload = currentTxFrame->peekDataAt(origFrame->getChunkLength(), payloadLength);
            frameCopy->insertAtBack(payload);
        }
        
        // Copy tags from original packet
        frameCopy->copyTags(*currentTxFrame);

        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime()
                      << ": sending frame with ID: " << newFrame->getId() << endl;
        }
        EV << "Node " << address << " at time " << simTime()
                  << ": sending frame with ID: " << newFrame->getId() << endl;

        EV << "Ter_Dlk_KiWan::sendData" <<endl;

        EV << "newFrame->getRepetition(): " << newFrame->getRepetition() <<endl;
        EV << "newFrame->getId(): " << newFrame->getId()<< endl;

        auto sequence   = dynamicPtrCast<const SequenceChunk>(frameCopy->peekData());
        int index = 0;
        for (const auto& chunk : sequence->getChunks()) {
            EV << "Chunk #" << index << ": " << chunk->getChunkType()
                    << " - length: " << chunk->getChunkLength() << endl;
            chunk->printToStream(EV, cLog::logLevel, 0);
            EV << "\n -"<<endl;
            index = index +1;
        }
        EV << "-------"<<endl;

        auto transmissionTag = frameCopy->addTagIfAbsent<statistics::CstTransmissionStatisticsTag>();
        satellite::Sat *sat  = check_and_cast<satellite::Sat *>(getSystemModule()->getSubmodule("satellite", 0));
        Ter *ter             = check_and_cast<Ter *>(getParentModule()->getParentModule());
        //double loRaTP        = ter->getSubmodule("app")->par("initialLoRaTP").doubleValue();
        //int loRaSF           = ter->getSubmodule("app")->par("initialLoRaSF");
        double timeToNextPacket = ter->getSubmodule("app")->par("timeToNextPacket").doubleValue();

        //EV << "loRaTP: " << loRaTP <<endl;


        float latDev  = float(ter->getLatitude());
        float longDev = float(ter->getLongitude());
        double elevSat_temp = sat->getElevation(*ter);
        float elevSat = float(elevSat_temp);
        //float loraTP  = float((mW(math::dBmW2mW(loRaTP)).get())/1000); // We split this value to put in the same range than dataset, since we use a Scaler this does not affect and should be in the same range.
        //float loraSF  = float(loRaSF);

        // COmpute Doppler frequency
        Hz originalFreq = Hz(ter->getSubmodule("app")->par("initialLoRaCF").doubleValue());

        Ter_Mob *ter_mob = check_and_cast<Ter_Mob *>(ter->getSubmodule("mob"));
        Ter_Mob *transmitterTerMobility  = dynamic_cast<mobility::Ter_Mob *>(ter_mob);
        Sat_Mob_SatelliteMobility_Standalone *receiverSatMobility     = dynamic_cast<mobility::Sat_Mob_SatelliteMobility_Standalone *>(getSystemModule()->getSubmodule("satellite", 0)->getSubmodule("mobility"));//(receiverMobility);
        double terminalLatDeg = transmitterTerMobility->getLatitude();
        double terminalLonDeg = transmitterTerMobility->getLongitude();
        double terminalAltKm  = transmitterTerMobility->getCurrentPosition().z / 1000.0; // m -> km
        double satelliteLatDeg = receiverSatMobility->getLatitude();
        double satelliteLonDeg = receiverSatMobility->getLongitude();
        double satelliteAltKm  = receiverSatMobility->getAltitude();


        cEcef terminalEcef(terminalLatDeg, terminalLonDeg, terminalAltKm);
        cEcef satelliteEcef(satelliteLatDeg, satelliteLonDeg, satelliteAltKm);

        // Use real ECEF velocity from satellite mobility (m/s)
        Coord rxVel;

        if (receiverSatMobility) {
            //EV_DETAIL << "Satellite real velocity (m/s): " << satMobility->getRealVelocity() << endl;
            EV_DETAIL << "Satellite real velocity (m/s): " << receiverSatMobility->getCurrentVelocityEcef() << endl;
            //rxVel = satMobility->getCurrentVelocityEcef();
            rxVel = receiverSatMobility->getCurrentVelocityEcef();
        }

        // Relative position vector in ECEF (km)
        Coord relativePos(
            satelliteEcef.getX() - terminalEcef.getX(),
            satelliteEcef.getY() - terminalEcef.getY(),
            satelliteEcef.getZ() - terminalEcef.getZ()
        );


        double distance = relativePos.length();
        EV_DETAIL << "computeDopplerFrequency: relative position (km): " << relativePos << ", distance: " << distance << " km" << endl;

        // Convert rxVel from m/s to km/s for consistency with relativePos (km)
        Coord rxVelKmPerS = rxVel / 1000.0;

        double relativeVelAlongLOS = (relativePos.x * rxVelKmPerS.x +
                                      relativePos.y * rxVelKmPerS.y +
                                      relativePos.z * rxVelKmPerS.z) / distance;
        // Positive radial velocity => satellite is approaching terminal
        double radialVelocity = -relativeVelAlongLOS; // km/s

        // Doppler: f_rx = f_tx * (c + v_r) / c
        double c = 299792.458; // km/s
        double dopplerShiftedFreqValue = originalFreq.get() * (c + radialVelocity) / c;
        double dopplerShift = dopplerShiftedFreqValue - originalFreq.get();
        EV_INFO << "calculate DopplerShift: " << dopplerShift <<endl;
        EV_INFO << "computeDopplerFrequency: original=" << originalFreq
                << ", radial_vel=" << radialVelocity
                << " km/s, shifted=" << dopplerShiftedFreqValue / 1e6
                << " MHz (shift=" << dopplerShift / 1e6 << " MHz)" << endl;

        float doppler = float(Hz(dopplerShift).get());
        transmissionTag->setDoppler(doppler);   // ACHF - Doppler calculado por el dispositivo (necesario para filas belowMask)
        float alt     = float((getSystemModule()->getSubmodule("satellite", 0)->getSubmodule("NoradModule"))->par("altitude").doubleValue());
        float raan    = float((getSystemModule()->getSubmodule("satellite", 0)->getSubmodule("NoradModule"))->par("raan").doubleValue());

        //double elevSat_temp  = sat->getElevation(*ter);
        transmissionTag->setElevSat(elevSat_temp);

        // New Features for KD
        double tx_start = simTime().dbl();
        int repetition = newFrame->getRepetition();
        transmissionTag->setPacketId(newFrame->getId());
        //transmissionTag->set
        transmissionTag->setTxStart(tx_start);
        transmissionTag->setRepetition(repetitionNumber);
        transmissionTag->setMixId(mixId);
        transmissionTag->setPropensity(propensity);

        if(randomizeSF_TP || mlBoxAvailableMLP_SFTP || mlBoxAvailableMLP_Policy_SFTP){
            //
            EV <<"randomizeSF_TP: " << randomizeSF_TP <<endl;
            EV <<"newFrame->getLoRaTP(): " << newFrame->getLoRaTP() <<endl;
            int aux_tp_dbm = math::mW2dBmW(newFrame->getLoRaTP());
            EV <<"aux_tp_dbm: " << aux_tp_dbm <<endl;
            transmissionTag->setRx_power_dbm_dev(computeReceptionPower(aux_tp_dbm));
        }else{
            transmissionTag->setRx_power_dbm_dev(computeReceptionPower());
        }


        //transmissionTag->setTxDuration(0);
        float loraTP = (mW(newFrame->getLoRaTP()).get())/1000 ;
        float loraSF = newFrame->getLoRaSF();


        EV << "time= " << simTime().dbl() <<endl;
        EV << "latDev=" << latDev
           << ", longDev=" << longDev
           << ", elevSat=" << elevSat
           << ", loraTP=" << loraTP
           << ", loraSF=" << loraSF
           << ", doppler=" << doppler
           << ", alt=" << alt
           << ", raan=" << raan << endl;

        //std::vector<float> myFeatures = std::vector<float>({latDev, longDev, elevSat, loraTP, loraSF, doppler, alt, raan});

        EV << "elevSat_temp= " << elevSat_temp <<endl;
        double transmissionId = (newFrame->getId() * 100) + (newFrame->getRepetition());


        double probML = -1;
        bool transmit = true;
        bool noMLBox  = true;
        if(mlBoxAvailable){
            /*
             * Transformer-Encoder
             * */
            noMLBox  = false;
            EV << "Transformer Input: "<< endl;
            //EV << "loraTP: " << loraTP <<endl;
            //EV << "loRaSF: " << loRaSF <<endl;
            EV << "newFrame "<< endl;
            EV << "frame->getLoRaTP(): " << newFrame->getLoRaTP() <<endl;
            EV << "mW(frame->getLoRaTP()): " << mW(newFrame->getLoRaTP()) <<endl;
            EV << "getLoraTP: "<< (mW(newFrame->getLoRaTP()).get())/1000 << endl; // Equal to Benoit MIgration

            EV << "getLoraSF: "<< newFrame->getLoRaSF() << endl;



            std::vector<double> myFeatures = {latDev, longDev, elevSat,loraTP, loraSF, doppler,alt, raan};
            // For Transformer
            std::vector<double> myFeatures_2 = mlBox->scaleFeatures(myFeatures);

            myFeatures_2.push_back(simTime().dbl());

            std::vector<double> output = mlBox->predict(myFeatures_2);
            transmit = static_cast<bool>(output[0]);
            // ACHF - regla de parada: -1 si no hay probabilidad (buffer incompleto o error) -> no actualiza cumMissProb
            probML   = output.size() > 1 ? output[1] : -1.0;

            if (transmit && elevSat < 10) {
                // el modelo aprobo, pero el satelite esta bajo la mascara
                numMLApprovedBelowMask++;
            }


            EV << "After execute model transmit: " << transmit <<endl;
            double element_vector = transmissionId;
            if (transmit)
                element_vector = element_vector + 0.1;

            EV << "Transformer element_vector: " << element_vector <<endl;
            vector_preds_Transformer.record(element_vector);

            // ACHF - misma regla de parada que la rama MLP KD
            if (transmit && useStopRule && (1.0 - cumMissProb) >= stopTarget) {
                // el mensaje ya tiene la entrega "asegurada"
                transmit = false;
                numSkippedByStopRule++;
                EV << "Stop rule: P(delivered) = " << 1.0 - cumMissProb << " >= " << stopTarget << " -> skip" << endl;
            }
        }else if (analyticalAvailable){
            /*
             * Analytical
             * */
            noMLBox  = false;
            double pred_analytical = predAnalytical->predict(loraSF, dopplerShift, timeToNextPacket);
            EV <<"pred_analytical: " << pred_analytical <<endl;
            transmit = static_cast<bool>(pred_analytical);

            EV << "After execute model: " << transmit <<endl;
        }else if(mlBoxAvailableBiLSTM){
            /*
             * Bi-LSTM
             * */
            noMLBox  = false;
            bool transmitBiLSTM = false;
            std::vector<double> myFeatures = {latDev, longDev, elevSat,loraTP, loraSF, doppler,alt, raan};

            // For LSTM
            std::vector<double> myFeatures_2 = mlBoxBiLSTM->scaleFeatures(myFeatures);
            myFeatures_2.push_back(simTime().dbl());
            std::vector<double> output = mlBoxBiLSTM->predict(myFeatures_2);


            transmit = static_cast<bool>(output[0]);
            EV << "After execute model: " << transmit <<endl;

            double element_vector = transmissionId;
            if (transmit)
                element_vector = element_vector + 0.1;

            EV << "BiLSTM element_vector: " << element_vector <<endl;
            vector_preds_BiLSTM.record(element_vector);


        }else if(mlBoxAvailableMLP){
            /*
             * MLP
             * */
            noMLBox  = false;
            bool transmitMLP = false;
            std::vector<double> myFeatures = {latDev, longDev, elevSat,loraTP, loraSF, doppler,alt, raan};

            // For LSTM
            std::vector<double> myFeatures_2 = mlBoxMLP->scaleFeatures(myFeatures);
            std::vector<double> output = mlBoxMLP->predict(myFeatures_2);


            transmit = static_cast<bool>(output[0]);
            EV << "After execute model: " << transmit <<endl;

            double element_vector = transmissionId;
            if (transmit)
                element_vector = element_vector + 0.1;

            EV << "MLP element_vector: " << element_vector <<endl;
            vector_preds_MLP.record(element_vector);

        }else if(mlBoxAvailableTwoBranches){
            /*
             * Two Branches model
             * */
            //mlBoxTwoBranches
            noMLBox  = false;
            bool transmitTwoBranches = false;
            std::vector<double> myFeatures = {latDev, longDev, elevSat,loraTP, loraSF, doppler,alt, raan};
            // For Two Branches
            std::vector<double> myFeatures_2 = mlBoxTwoBranches->scaleFeatures(myFeatures);

            myFeatures_2.push_back(simTime().dbl());
            // Add two times, one for the position encoding the other for the input
            myFeatures_2.push_back(simTime().dbl());

            std::vector<double> output = mlBoxTwoBranches->predict(myFeatures_2);
            transmit = static_cast<bool>(output[0]);

            EV << "After execute model transmit: " << transmit <<endl;
            double element_vector = transmissionId;
            if (transmit)
                element_vector = element_vector + 0.1;

            //EV << "Transformer element_vector: " << element_vector <<endl;
            //vector_preds_Transformer.record(element_vector);
        }else if(mlBoxAvailableMLPKD){
            /*
             * MLP KD
             * */
            // New order for the inputs in MLP_KD
            // Check the input of each model
            noMLBox  = false;
            //dopplerShift", "elevSat", "latDev", "longDev", "loraTP", "loraSF", "alt", "raan
            std::vector<double> myFeatures = {doppler, elevSat, latDev, longDev, loraTP, loraSF ,alt}; // raan

            // For MLP KD
            std::vector<double> myFeatures_2 = mlBoxMLPKD->scaleFeatures(myFeatures);
            std::vector<double> output = mlBoxMLPKD->predict(myFeatures_2);


            transmit = static_cast<bool>(output[0]);
            probML   = output.size() > 1 ? output[1] : 1.0;

            if (transmit && elevSat < 10) {
                numMLApprovedBelowMask++;   // el modelo aprobó, pero el satélite está bajo la máscara
            }


            // ACHF - moneda: solo en slots visibles que el MLP aprobo (p >= threshold)
            if (transmit && useMLCoin && elevSat >= 10) {
                double u = uniform(0, 1, mlCoinRng);
                if (u >= mlCoinProb) {
                    transmit = false;
                    numSkippedByMLCoin++;
                }
                EV << "ML coin: u = " << u << ", prob = " << mlCoinProb << " -> " << (transmit ? "TX" : "skip") << endl;
            }


            EV << "After execute model: " << transmit <<endl;
            if (transmit && useStopRule && (1.0 - cumMissProb) >= stopTarget) {
                // el mensaje ya tiene la entrega "asegurada"
                transmit = false;
                numSkippedByStopRule++;
                EV << "Stop rule: P(delivered) = " << 1.0 - cumMissProb << " >= " << stopTarget << " -> skip" << endl;
            }

        }else if(mlBoxAvailableMLP_SFTP){
            transmit = (chosenCombo >= 0);     // el SF/TP ya se fijo anteriormente

        }else if(mlBoxAvailableMLP_Policy_SFTP){
            transmit = (chosenCombo >= 0);     // el SF/TP ya se fijo anteriormente

        }else if (useCoin) {
            // 50/50 para transmitir
            //transmit = bernoulli(0.5);
            transmit = bernoulli(coindOdds, 1);

            if (transmit) {
                EV << "COIN - Transmitir." << endl;
            } else {
                EV << "COIN - No transmitir" << endl;
            }
        }else if (visBudget > 0) { // Se activa con budget de limitaciones
            bool visibleNow = elevSat >= 10;
            int  left       = visBudget - visSentInMsg;     // copias que aun puedo enviar
            EV << "FV/RV activado" <<endl;
            EV << "visBudget: " << visBudget <<endl;
            EV << "visSentInMsg before transmit: " << visSentInMsg <<endl;

            if (!visibleNow || left <= 0) { // Ya no hay budget
                transmit = false;
            } else if (visPolicy == "first") { // hay presupuesto y es politica first
                // FV_k: el slot visible actual es uno de los primeros k visibles
                transmit = true;
            } else {
                // RV_k: slot visible y con presupuesto -> transmitir con probabilidad visProb (sin información del futuro)
                transmit = uniform(0, 1, visRng) < visProb;
            }
        }

        if(noMLBox){
            // Only used with NoML and Coin
            if(elevSat < 10)
                transmit = false;
        }else{
            // Apply the filter for any option even for ML options.
            if(elevSat < 10)
                transmit = false;
        }

        // ACHF - geometric baseline: copia en la que ni TP_max cierra el enlace
        if (transmit && geometricNoCloseNow) {
            if (geometricCancel) { // no se transmite y visSentInMsg NO sube
                // FV/RV conserva el presupuesto para un slot visible posterior
                transmit = false;
                numGeometricCancelled++;
            } else {
                numGeometricNoCloseTx++;
            }
        }

        if(transmit){
            sendDown(frameCopy);
            this->numTransmissionsApproved++;
            currentTxCountML++;

            if (visBudget > 0){
                visSentInMsg++;     // FV/RV: una copia menos del presupuesto
                EV << "visSentInMsg after transmit: " << visSentInMsg <<endl;
            }


            // ACHF - KD
            if (probML >= 0) {
                cumMissProb *= (1.0 - stopGamma * probML);
                sumApprovedProb += probML;
            }

            // n_prev sube en 1 cada vez que el nodo transmite, llegue o no (el nodo no sabe si llego)
            if (mlBoxAvailableMLP_Policy_SFTP) {
                if (msgPolicyTx >= 1)
                    numPolicyRepeats++;
                msgPolicyTx++;
            }
        }

        //sendDown(frameCopy);

        this->numTransmissions++;

        // Si elevSat >=10, registrar oportunidad de visibilidad.
        if(elevSat >= 10){
            msgVisibleOpp++;
        }else {
            numOppBelowMask++;
        }

        // Increment transmission counter
        currentTxCount++;

        // Schedule next transmission if not at limit
        if (currentTxCount < Ntx) {
            // Schedule next transmission after ttxIdle delay randomly
            ttxIdle = uniform(ttxIdle_min, ttxIdle_max);
            if (debugOutput) {
                std::cout << "Node " << address << " at time " << simTime() << ": scheduling next transmission in window #" << currentTwCount
                        << " after " << ttxIdle << " seconds" << endl;
            }
            EV << "Node " << address << " at time " << simTime() << ": scheduling next transmission in window #" << currentTwCount
                    << " after " << ttxIdle << " seconds" << endl;
            scheduleAt(simTime() + ttxIdle, this->eventTransmitData);
        }
    }
}

void Ter_Dlk_KiWan::sendDown(cMessage *message)
{
    // Send down to physical layer through the standard lowerLayerOut gate
    send(message, "lowerLayerOut");
}


Packet *Ter_Dlk_KiWan::encapsulate(Packet *msg) {
    EV << "Ter_Dlk_KiWan::encapsulate"<<endl;
    auto frame = makeShared<KiWanFrame>();
    frame->setKind(UL_DATA);
    frame->setId(globalPacketID); // Use the shared global packet ID
    frame->setReceiverAddress(MacAddress::BROADCAST_ADDRESS);
    frame->setTransmitterAddress(this->getAddress());
    frame->setLoRaSF(LoRaSF);

    // ACHF
    //loraTag->setPower(mW(math::dBmW2mW(loRaTP)));
    //El input es en dBm, lo pasamos a MW. Esto deberia hacerse en la
    //frame->setLoRaTP(LoRaTP);
    frame->setLoRaTP(mW(math::dBmW2mW(LoRaTP)).get());



    frame->setLoRaCR(LoRaCR);
    frame->setLoRaBW(inet::units::values::Hz(LoRaBW));
    frame->setLoRaCF(inet::units::values::Hz(LoRaCF));
    frame->setSrcId(this->getId());

    frame->setQueuedAt(simTime().dbl());

    frame->setChunkLength(b(128));    
    msg->insertAtFront(frame);

    globalPacketID++; // Increment the global packet ID
    return msg;
}

void Ter_Dlk_KiWan::receiveSignal(cComponent *source, simsignal_t signalID, intval_t value, cObject *details)
{
    Enter_Method_Silent();
    if (signalID == IRadio::transmissionStateChangedSignal) {
        IRadio::TransmissionState newRadioTransmissionState = (IRadio::TransmissionState)value;
        if (transmissionState == IRadio::TRANSMISSION_STATE_TRANSMITTING && newRadioTransmissionState == IRadio::TRANSMISSION_STATE_IDLE) {
            this->radio->setRadioMode(IRadio::RADIO_MODE_SLEEP);
        }
        transmissionState = newRadioTransmissionState;
    }
}

void Ter_Dlk_KiWan::startDetection() {
    currentState = KIWAN_DETECT;
    currentDetectCount = 0;
    satelliteDetected = false;
    
    // Schedule first detection batch after random delay
    double tsdStart = uniform(tsdStart_min, tsdStart_max);
    if (debugOutput) {
        std::cout << "Node " << address << " at time " << simTime() << ": scheduling first detection batch after " << tsdStart << " seconds" << endl;
    }
    scheduleAt(simTime() + tsdStart, this->eventStartDetection);
}

void Ter_Dlk_KiWan::startDetectionBatch() {
    if (currentDetectCount < Ndetect && !satelliteDetected) {
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": starting detection batch #" << (currentDetectCount + 1) << " of " << Ndetect << endl;
        }
        
        currentSyncCount = 0;
        currentDetectCount++;
        
        // Schedule first detection period in this batch
        scheduleAt(simTime(), this->eventDetectionPeriod);
    } else {
        // Detection complete - only proceed if satellite was detected
        if (satelliteDetected) {
            if (debugOutput) {
                std::cout << "Node " << address << " at time " << simTime() << ": satellite detected, starting transmissions in window #" << currentTwCount << endl;
            }
            currentState = KIWAN_TRANSMIT;
            startTransmissionsInWindow();
        } else {
            // All detection batches completed without detection - skip this transmission window
            if (debugOutput) {
                std::cout << "Node " << address << " at time " << simTime() << ": all detection batches completed without detection, skipping transmission window #" << currentTwCount << endl;
            }
            // Return to IDLE - next window is already scheduled from startTransmissionWindow
            currentState = KIWAN_IDLE;
        }
    }
}

void Ter_Dlk_KiWan::performDetection() {
    if (currentSyncCount < NsdSync && !satelliteDetected) {
        numDetectionAttempts++;
        
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": performing detection #" << (currentSyncCount + 1) 
                    << " in batch #" << currentDetectCount << endl;
        }
        
        // Set radio to receiver mode for detection
        this->radio->setRadioMode(IRadio::RADIO_MODE_RECEIVER);
        
        // Check if satellite is in view
        bool satelliteInView = isSatelliteInView();

        const double initialListen = detectInitialListen;
        const double successExtraMin = detectSuccessExtraMin;
        const double successExtraMax = detectSuccessExtraMax;
        const double missExtra = detectMissExtra;

        pendingSatelliteInView = satelliteInView;
        pendingDetectionSuccess = false;
        pendingExtraListen = 0.0;
        pendingTotalListen = initialListen;
        pendingRandValue = 0.0;

        if (satelliteInView) {
            // Probabilistic detection after initial listen
            double randValue = uniform(0.0, 1.0);
            pendingRandValue = randValue;
            if (randValue < satelliteDetectionProbability) {
                pendingDetectionSuccess = true;
                pendingExtraListen = uniform(successExtraMin, successExtraMax);
            } else {
                pendingExtraListen = missExtra;
            }
            pendingTotalListen = initialListen + pendingExtraListen;
        }

        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": detection listen for "
                      << pendingTotalListen << " seconds (satelliteInView=" << pendingSatelliteInView
                      << ", rand=" << pendingRandValue << ", success=" << pendingDetectionSuccess << ")" << endl;
        }

        currentSyncCount++;

        // Schedule end of listening for this detection period
        scheduleAt(simTime() + pendingTotalListen, this->eventDetectionListenEnd);
    }
}

void Ter_Dlk_KiWan::handleDetectionListenEnd() {
    // End of listening period for this detection attempt
    this->radio->setRadioMode(IRadio::RADIO_MODE_SLEEP);

    if (pendingSatelliteInView && pendingDetectionSuccess) {
        satelliteDetected = true;
        numSuccessfulDetections++;

        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": satellite DETECTED (prob: "
                      << satelliteDetectionProbability << ", rand: " << pendingRandValue << ")" << endl;
        }

        // Cancel any pending detection events
        cancelEvent(this->eventDetectionPeriod);
        cancelEvent(this->eventDetectionBatchEnd);

        currentState = KIWAN_TRANSMIT;
        startTransmissionsInWindow();
        return;
    }

    if (pendingSatelliteInView && !pendingDetectionSuccess && debugOutput) {
        std::cout << "Node " << address << " at time " << simTime() << ": satellite in view but not detected (prob: "
                  << satelliteDetectionProbability << ", rand: " << pendingRandValue << ")" << endl;
    }
    if (!pendingSatelliteInView && debugOutput) {
        std::cout << "Node " << address << " at time " << simTime() << ": no satellite in view (elevation < "
                  << minimumElevation << " deg)" << endl;
    }

    // Schedule next detection period or end batch
    if (currentSyncCount < NsdSync) {
        scheduleAt(simTime() + tsyncIdle, this->eventDetectionPeriod);
    } else {
        handleDetectionBatchEnd();
    }
}

void Ter_Dlk_KiWan::handleDetectionBatchEnd() {
    if (debugOutput) {
        std::cout << "Node " << address << " at time " << simTime() << ": detection batch #" << currentDetectCount << " completed" << endl;
    }
    
    // Turn off radio
    this->radio->setRadioMode(IRadio::RADIO_MODE_SLEEP);
    
    if (satelliteDetected) {
        // Satellite was detected, proceed to transmissions in current window
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": satellite detected, starting transmissions in window #" << currentTwCount << endl;
        }
        currentState = KIWAN_TRANSMIT;
        startTransmissionsInWindow();
    } else if (currentDetectCount < Ndetect) {
        // Schedule next detection batch (stay in DETECT state)
        scheduleAt(simTime() + tsdIdle, this->eventStartDetection);
    } else {
        // All detection batches completed without detection - skip this transmission window
        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": all detection batches completed without detection, skipping transmission window #" << currentTwCount << endl;
        }
        // Return to IDLE - next window is already scheduled from startTransmissionWindow
        currentState = KIWAN_IDLE;
    }
}

bool Ter_Dlk_KiWan::isSatelliteInView() {
    // Get terminal's mobility
    cModule *terminalNode = getParentModule()->getParentModule();
    cModule *mobilityModule = terminalNode->getSubmodule("mob"); 
    if (!mobilityModule) {
        EV_WARN << "No mobility module found for terminal" << endl;
        return false;
    }
    
    auto terminalMobility = dynamic_cast<mobility::Ter_Mob *>(mobilityModule);
    if (!terminalMobility) {
        EV_WARN << "Mobility module is not Ter_Mob type" << endl;
        return false;
    }
    
    double terminalLatDeg = terminalMobility->getLatitude();
    double terminalLonDeg = terminalMobility->getLongitude();
    double terminalAltKm = terminalMobility->getCurrentPosition().z / 1000.0; // Convert to km
    
    // Get the radio medium to access all radios
    cModule *networkModule = getSimulation()->getSystemModule();
    cModule *mediumModule = nullptr;
    
    // Search for medium module
    for (cModule::SubmoduleIterator it(networkModule); !it.end(); ++it) {
        cModule *submodule = *it;
        if (strstr(submodule->getFullName(), "medium") != nullptr || 
            strstr(submodule->getNedTypeName(), "Medium") != nullptr) {
            mediumModule = submodule;
            break;
        }
    }
    
    if (!mediumModule) {
        EV_WARN << "Could not find radio medium module" << endl;
        return false;
    }
    
    // Get list of all radios from medium
    auto radioMedium = dynamic_cast<IRadioMedium *>(mediumModule);
    if (!radioMedium) {
        EV_WARN << "Medium module is not IRadioMedium type" << endl;
        return false;
    }
    // Check all radios for satellites using the medium communication cache
    const ICommunicationCache *communicationCache = radioMedium->getCommunicationCache();
    if (!communicationCache) {
        EV_WARN << "Radio medium has no communication cache" << endl;
        return false;
    }

    bool satelliteInView = false;
    communicationCache->mapRadios([&] (const IRadio *radio) {
        if (satelliteInView || radio == nullptr)
            return;

        const IMobility *mobility = radio->getAntenna()->getMobility();
        auto satMobility = dynamic_cast<const mobility::Sat_Mob_SatelliteMobility *>(mobility);
        if (!satMobility)
            return;

        double satelliteLatDeg = satMobility->getLatitude();
        double satelliteLonDeg = satMobility->getLongitude();
        double satelliteAltKm = satMobility->getAltitude();

        // Compute elevation angle using same approach as CustomMedium
        cEcef terminalEcef(terminalLatDeg, terminalLonDeg, terminalAltKm);
        cEcef satelliteEcef(satelliteLatDeg, satelliteLonDeg, satelliteAltKm);

        const double dx = (satelliteEcef.getX() - terminalEcef.getX()) / 1000.0; // km
        const double dy = (satelliteEcef.getY() - terminalEcef.getY()) / 1000.0; // km
        const double dz = (satelliteEcef.getZ() - terminalEcef.getZ()) / 1000.0; // km

        const double latRad = terminalLatDeg * M_PI / 180.0;
        const double lonRad = terminalLonDeg * M_PI / 180.0;
        const double sinLat = std::sin(latRad);
        const double cosLat = std::cos(latRad);
        const double sinLon = std::sin(lonRad);
        const double cosLon = std::cos(lonRad);

        // Local ENU (East-North-Up) coordinates
        const double east = -sinLon * dx + cosLon * dy;
        const double north = -sinLat * cosLon * dx - sinLat * sinLon * dy + cosLat * dz;
        const double up = cosLat * cosLon * dx + cosLat * sinLon * dy + sinLat * dz;

        const double slantRange = std::sqrt(east * east + north * north + up * up);
        const double elevationRad = std::asin(up / slantRange);
        const double elevationDeg = elevationRad * 180.0 / M_PI;

        if (debugOutput) {
            std::cout << "Node " << address << " at time " << simTime() << ": checking satellite at elevation " << elevationDeg << " degrees" << endl;
        }

        if (elevationDeg >= minimumElevation) {
            EV << "Satellite in view with elevation " << elevationDeg << " >= " << minimumElevation << " degrees" << endl;
            satelliteInView = true;
        }
    });

    return satelliteInView;
}


void Ter_Dlk_KiWan::loadMix() {
    EV << " Ter_Dlk_KiWan::loadMix() "<<endl;
    std::string path = par("mixFile").stdstringValue();
    useMixFile = randomizeSF_TP && !path.empty();

    if (!useMixFile)
        return;

    if (SF_max - SF_min != 2 || TP_max - TP_min != 2)
        throw cRuntimeError("mixFile requiere exactamente 3 valores de SF y 3 de TP");


    // Misma clave que el nombre del CSV de SFTP_TransmissionStatistics
    cModule *sys        = getSystemModule();
    cModule *norad      = sys->getSubmodule("satellite", 0)->getSubmodule("NoradModule");
    std::string split   = sys->par("train_or_test").stdstringValue();

    int alt  = int(norad->par("altitude").doubleValue());
    int raan = int(norad->par("raan").doubleValue());

    EV << "alt: " << alt << endl;
    EV << "raan: " << raan << endl;

    const char *repStr  = getEnvir()->getConfigEx()->getVariable("repetition");
    int seed            = repStr ? std::stoi(repStr) : 0;
    EV << "seed: " << seed << endl;

    std::ifstream in(path);
    if (!in.is_open())
        throw cRuntimeError("No se pudo abrir mixFile '%s'", path.c_str());

    // Leemos el archivo CSV
    std::string line;
    std::getline(in, line);     // cabecera
    while (std::getline(in, line)) {
        std::replace(line.begin(), line.end(), ',', ' ');
        std::istringstream row(line);
        std::string rSplit;
        int rAlt, rRaan, rSeed, rId;
        std::array<double, 3> sf, tp;
        if (row >> rSplit >> rAlt >> rRaan >> rSeed >> rId >> sf[0] >> sf[1] >> sf[2] >> tp[0] >> tp[1] >> tp[2]
                && rSplit == split && rAlt == alt && rRaan == raan && rSeed == seed) {
            mixId = rId;
            pSF = sf;
            pTP = tp;

            EV << "mixId: "<< mixId <<endl;
            EV << "Valores pSF: [" << pSF[0] << ", " << pSF[1] << ", " << pSF[2] << "]" << endl;
            EV << "Valores pTP: [" << pTP[0] << ", " << pTP[1] << ", " << pTP[2] << "]" << endl;
            return;
        }
    }
    throw cRuntimeError("Sin mezcla para split=%s alt=%d raan=%d seed=%d en '%s'", split.c_str(), alt, raan, seed, path.c_str());
}

int Ter_Dlk_KiWan::drawWeighted(const std::array<double, 3>& p, double& prob) {
    // RNG local 1 = stream propio (mac.rng-1 = 1, seed-1-mt)
    // El tercer parametro es el q hace referencia al rng-1 definido en el ini.
    double u = uniform(0.0, 1.0, 1); // Numero al azar usando rng 1
    int i = (u < p[0]) ? 0 : (u < p[0] + p[1]) ? 1 : 2; //posicion elegida 0, 1, 2
    prob = p[i];    // Guarda El peso de esa posicion
    return i;       // devuelve a posicion
}

MacAddress Ter_Dlk_KiWan::getAddress() {
    return address;
}


// ACHF
double Ter_Dlk_KiWan::sensitivityDbm(int sf, int bw) {
    // Mismos valores que LoRaReceiver::getSensitivity (Semtech SX1272/73), BW 125 kHz

    if (bw != 125000)
        throw cRuntimeError("geometricTP: only LoRaBW = 125 kHz is supported (got %d)", bw);

    switch (sf) {
        case 7:  return -124.0;
        case 8:  return -127.0;
        case 9:  return -130.0;
        case 10: return -133.0;
        case 11: return -135.0;
        case 12: return -137.0;
    }
    throw cRuntimeError("geometricTP: no sensitivity for SF %d", sf);
}


int Ter_Dlk_KiWan::geometricMinTP(int sf) {
    // TP minima de [TP_min, TP_max] cuya potencia recibida estimada supera la sensibilidad del SF + margen.
    // computeReceptionPower usa la distancia nodo-satelite de este instante, la misma perdida de trayecto
    // (radioMedium) y la misma ganancia de antena que el receptor:
    // Esto es lo es lo que el nodo puede calcular con su
    // posicion y la efemeride del satelite, sin downlink.

    double threshold = sensitivityDbm(sf, LoRaBW) + geometricTPMargin;
    for (int tp = TP_min; tp <= TP_max; ++tp) {
        if (computeReceptionPower(tp) >= threshold)
            return tp;
    }
    numGeometricNoClose++;
    return -1;   // ninguna TP cierra el enlace: devuelve -1
}

} // namespace mac
