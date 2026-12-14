//
// This program is free software: you can redistribute it and/or modify
// it under the terms of the GNU Lesser General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// This program is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU Lesser General Public License for more details.
//
// You should have received a copy of the GNU Lesser General Public License
// along with this program.  If not, see http://www.gnu.org/licenses/.
//

package Nodes._10_Terminal._20_Data_Link.Transmission_Predictor;
import Global.Base.MLBox.Base_MLBox;

simple Transmission_Predictor_MLP_Policy_SFTP_hotspot extends Base_MLBox{
    parameters:
        @display("i=block/app");
        @class(mlbox::Transmission_Predictor_MLP_Policy_SFTP_hotspot);
        object scaler = default({});      // scaler.json leido con readJSON() en el .ini
        int isHotspot = default(-1);					  // 1 si, 0 no, default -1
}