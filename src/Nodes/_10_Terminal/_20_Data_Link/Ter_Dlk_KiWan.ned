package Nodes._10_Terminal._20_Data_Link;

import inet.linklayer.base.MacProtocolBase;
import inet.linklayer.contract.IMacProtocol;
import inet.queueing.contract.IPacketQueue;

import Nodes._10_Terminal._20_Data_Link.Transmission_Predictor.Transmission_Predictor_Analytical;
import Nodes._10_Terminal._20_Data_Link.Transmission_Predictor.Transmission_Predictor;
import Nodes._10_Terminal._20_Data_Link.Transmission_Predictor.Transmission_Predictor_BiLSTM;
import Nodes._10_Terminal._20_Data_Link.Transmission_Predictor.Transmission_Predictor_MLP;
import Nodes._10_Terminal._20_Data_Link.Transmission_Predictor.Transmission_Predictor_TwoBranches;
import Nodes._10_Terminal._20_Data_Link.Transmission_Predictor.Transmission_Predictor_MLP_KD;
import Nodes._10_Terminal._20_Data_Link.Transmission_Predictor.Transmission_Predictor_MLP_SFTP;
import Nodes._10_Terminal._20_Data_Link.Transmission_Predictor.Transmission_Predictor_MLP_Policy_SFTP;
import Nodes._10_Terminal._20_Data_Link.Transmission_Predictor.Transmission_Predictor_MLP_Policy_SFTP_hotspot;

module Ter_Dlk_KiWan extends MacProtocolBase like IMacProtocol
{
    parameters:
        @class(mac::Ter_Dlk_KiWan);

        // Radio configuration
        string radioModule = default("^.^.phy.radio");        // Path to radio module
        string address @mutable = default("auto");      // MAC address, 'auto' for auto-assigned
        int mtu = default(1500);                        // Maximum Transmission Unit

        // Mac parameters
        double ttwDuration @unit(s) = default(900s);    // Duration of transmission window
        double ttwIdle @unit(s) = default(0s);          // Idle time between transmission windows
        double ttxStart_min @unit(s) = default(0s);     // Minimum time to start first transmission
        double ttxStart_max @unit(s) = default(60s);    // Maximum time to start first transmission
        double ttxIdle_min @unit(s) = default(90s);     // Minimum idle time between transmissions
        double ttxIdle_max @unit(s) = default(110s);    // Maximum idle time between transmissions

        int Ntw = default(1);                           // Number of transmission windows
        int Ntx = default(6);                           // Number of transmissions per window

        // Satellite detection parameters
        bool enableSatDetect = default(false);          // Enable satellite detection mechanism
        double tsdStart_min @unit(s) = default(0s);     // Minimum time before first detection period
        double tsdStart_max @unit(s) = default(60s);    // Maximum time before first detection period
        int Ndetect = default(4);                       // Number of detection batches
        int NsdSync = default(2);                       // Number of detection periods per batch
        double tsyncIdle @unit(s) = default(60s);        // Idle time between detection periods in a batch
        double tsdIdle @unit(s) = default(240s);         // Idle time between detection batches
        double satelliteDetectionProbability = default(0.9); // Probability of detecting satellite when in view
        double minimumElevation = default(5.0);         // Minimum elevation angle (degrees) for satellite detection

        // Satellite detection listen timings
        double detectInitialListen @unit(s) = default(0.330s);    // Initial listen duration
        double detectSuccessExtraMin @unit(s) = default(0.075s);  // Min extra listen when detected
        double detectSuccessExtraMax @unit(s) = default(1.670s);  // Max extra listen when detected
        double detectMissExtra @unit(s) = default(1.670s);        // Extra listen when miss in view

        // lora parameters
        int LoRaSF = default(10);
        double LoRaTP = default(25);
        double LoRaCF = default(868000000);
        int LoRaBW = default(125000);
        int LoRaCR = default(1);
		
		bool useMLBox = default(false);		
		bool useMLBoxBiLSTM = default(false);
		bool useAnalytical = default(false);
		bool useMLBoxMLP = default(false);
		bool useMLBoxTwoBranches = default(false);
		bool useMLBoxMLPKD = default(false);
		bool useCoin = default(false);
		double coinOdds = default(0.5);
		
		// ACHF - moneda despues del filtro del MLP: si p >= threshold, transmite con probabilidad mlCoinProb
		bool useMLCoin 	  = default(false);
		double mlCoinProb = default(0.5);
		int mlCoinRng     = default(1);     // RNG local de la moneda (no toca el rng 0 = trafico y tiempos)
		
		
        // Baselines sin ML con mascara
        int    visBudget = default(0); // como máximo k copias por mensaje solo en slots visibles (elev >= 10), con 0 desactivado
        string visPolicy = default("first"); 	// "first"  -> FV_k: los primeros k slots visibles
        										// "random" -> RV_k: cada slot visible se transmite con probabilidad visProb
        int    visRng    = default(1);          // RNG local del sorteo de RV (no toca el rng 0 = tráfico y tiempos)		
        double visProb 	 = default(0.5);		// Probabilidad de transmitir en cada slot visible
		
		bool useMLBoxMLP_SFTP = default(false);
		bool useMLBoxMLP_Policy_SFTP = default(false);
		bool useMLBoxMLP_Policy_SFTP_hotspot = default(false);   // misma politica con la entrada is_hotspot
		int  policyRng = default(1);          // indice de RNG local para el sorteo de la politica
		
		bool randomizeSF_TP = default(false);
		int SF_min = default(10);
		int SF_max = default(12);
		int TP_min = default(12);//dbm
		int TP_max = default(14);//dbm
		
		// Baseline with geometric informacion: con randomizeSF_TP el SF sale del mix y la TP es la minima de [TP_min, TP_max]
        // cuya potencia recibida estimada (computeReceptionPower) supera la sensibilidad del SF + el margen
        bool   geometricTP       = default(false);
        double geometricTPMargin = default(0);    // dB sobre la sensibilidad

		
        string geometricNoClose  = default("tp_max"); // Que hacer si ni TP_max cierra el enlace:
        //   "tp_max": transmite con TP_max (14)
        //   "cancel": no transmite la copia

		string mixFile = default("");
		
		bool useStopRule = default(false);
		double stopTarget = default(0.9);
		// < 1 corrige que los intentos de un mismo mensaje no son independientes
		double stopGamma = default(1.0);
		
		
    submodules:
        queue: <default("DropTailQueue")> like IPacketQueue {
            parameters:
                packetCapacity = default(-1);
                @display("p=100,100;q=l2queue");
        }
		mlBox: Transmission_Predictor if useMLBox{
			 @display("p=100,250");
		}
	
		mlBoxBiLSTM: Transmission_Predictor_BiLSTM if useMLBoxBiLSTM{
			 @display("p=100,250");
		}		
		
		predAnalytical: Transmission_Predictor_Analytical if useAnalytical{
		    @display("p=100,250");
		}
		
		mlBoxMLP: Transmission_Predictor_MLP if useMLBoxMLP{
			 @display("p=100,250");
		}
		mlBoxTwoBranches : Transmission_Predictor_TwoBranches if useMLBoxTwoBranches{
		    @display("p=100,250");
		}
				
		mlBoxMLPKD: Transmission_Predictor_MLP_KD if useMLBoxMLPKD{
			 @display("p=100,250");
		}
		
		mlBoxMLP_SFTP: Transmission_Predictor_MLP_SFTP if useMLBoxMLP_SFTP{
		    @display("p=100,250");
		}
		mlBoxMLP_Policy_SFTP: Transmission_Predictor_MLP_Policy_SFTP if useMLBoxMLP_Policy_SFTP {
            @display("p=100,250");
        }
        mlBoxMLP_Policy_SFTP_hotspot: Transmission_Predictor_MLP_Policy_SFTP_hotspot if useMLBoxMLP_Policy_SFTP_hotspot {
			@display("p=100,250");
		}
}
