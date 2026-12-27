# **VSCP4CANToolBox**

**VSCP4CANToolBox** is a set of diagnostic and configuration tools designed for working with the [VSCP (Very Simple Control Protocol)](https://www.vscp.org/) [(Level I VSCP events)](https://grodansparadis.github.io/vscp-doc-spec/#/./vscp_level_i_specifics) on the CAN bus.

The application was created in **Python**, using the **CustomTkinter** library to build the user interface. This combination guarantees not only stability but also a modern, aesthetic appearance of the application. The interface is fully scalable and maintains visual consistency across all supported operating systems: Windows, Linux, and macOS.

## **Table of Contents**

- [**VSCP4CANToolBox**](#vscp4cantoolbox)
  - [**Table of Contents**](#table-of-contents)
  - [**Features**](#features)
  - [**Architecture**](#architecture)
  - [**HIL harness**](#hil-harness)
    - [**Example: CAN Touch Switch virtual panel (`vpanel`)**](#example-can-touch-switch-virtual-panel-vpanel)
  - [**Supported Hardware**](#supported-hardware)
  - [**gs\_usb Configuration (Windows)**](#gs_usb-configuration-windows)
  - [**Requirements**](#requirements)
  - [**Installation**](#installation)
    - [1. Cloning the Repository](#1-cloning-the-repository)
    - [2. Automatic Installation (Recommended)](#2-automatic-installation-recommended)
    - [3. Manual Installation (Alternative)](#3-manual-installation-alternative)
  - [**Running**](#running)
  - [**Quick Start**](#quick-start)
  - [**Troubleshooting**](#troubleshooting)
  - [**Contributing**](#contributing)
  - [**License**](#license)
  - [**Support**](#support)

## **Features**

The tool offers a range of functions essential for deploying VSCP-based automation systems:

* **Modern Interface:** Aesthetic and scalable User Interface (GUI) based on the CustomTkinter library, ensuring a modern look and consistency across different operating systems.

  <details>
  <summary>📷 View Application Appearance (click to expand)</summary>
  <img src="./docs/images/main_window.png" alt="App GUI" width="100%">
  </details>

* **Node Discovery:** The module offers two modes for detecting devices on the network:
  * **Scan (Range):** Active scanning of a defined address range (from *Start ID* to *Stop ID*).
  * **Auto-discovery:** Passive mode running in the background. The application listens for events indicating a node's presence (Class: `PROTOCOL`; Type: `NEW_NODE_ONLINE` or Class: `INFORMATION`; Type: `NODE_HEARTBEAT`). Upon detecting activity, if the node is not yet on the list, it is queried (Class: `PROTOCOL`; Type: `WHO_IS_THERE`) and added to the found devices.

  <details>
  <summary>📷 View Scan Panel (click to expand)</summary>
  <br>
  <img src="./docs/images/node_discovery.png" alt="Node Scanning" width="100%">
  </details>

* **VSCP/CAN Sniffer:** Real-time frame viewing with VSCP class and event type decoding.
  * **Filtering:** Advanced filtering options allow you to display only relevant messages. You can filter by Node ID, VSCP Class, Event Type, or Priority, and mark any rule as **Exclude (NOT)** to hide matching events (e.g. show everything except node heartbeats). This facilitates debugging in high-traffic networks.

  <details>
  <summary>📷 View Preview (click to expand)</summary>
  <br>
  <img src="./docs/images/sniffer_view.png" alt="VSCP Sniffer" width="100%">
  </details>

  <details>
  <summary>📷 View Filter Options (click to expand)</summary>
  <img src="./docs/images/filter_options.png" alt="VSCP Filter Options" width="100%">
  </details>

* **Message Actions:** An advanced module for defining and executing automated VSCP events. Users can configure target events and trigger them based on three modes:
  * **Manual:** Triggered immediately by user interaction.
  * **Periodic:** Sent repeatedly at a defined time interval (ms).
  * **Reactive:** Sent automatically in response to specific incoming VSCP events, featuring dynamic payload matching and optional execution delays.

  <details>
  <summary>📷 View Actions Configuration (click to expand)</summary>
  <br>
  <img src="./docs/images/actions_config.png" alt="Actions Configuration" width="100%">
  </details>

* **Register Configuration:** Read and write device configuration registers (compliant with VSCP specification).

  <details>
  <summary>📷 View Register Editor (click to expand)</summary>
  <img src="./docs/images/registers_config_1.png" alt="Register Configuration" width="100%"><br>
  <img src="./docs/images/registers_config_2.png" alt="Register Configuration" width="100%">
  </details>

* **Register Configuration Profiles:** The Registers tab context menu offers **Save configuration...** and **Load configuration...** for versioned JSON configuration profiles.
  * **Save configuration...** selects which application registers (`std`, read/write, page >= 0, offset `0x00`–`0x7F` from the MDF) to store. The selection can be filtered and pruned, so device-specific registers (e.g. zone/subzone assignments, per-channel index/zone or RTC calibration) can be excluded or removed from the file; standard VSCP registers (`0x80`–`0xFF`) are never part of a profile.
  * **Load configuration...** validates and previews the file before writing. A profile is sparse: only registers present in the file are written, all others are left untouched.
  * **Safety:** loading is blocked when the profile device identity (name, model, manufacturer) does not match the target MDF (e.g. a panel profile on an actuator), and warns when the register-map SHA-256 fingerprint differs (different MDF/firmware version). Identity comes from the MDF loaded for the node (devices do not report a separate product ID on the bus). Entries outside the target map, read-only registers, out-of-range values and duplicates are rejected; invalid entries must be explicitly unchecked in the preview.
  * After restoring, the tool reports verified writes, readback mismatches and transfer errors, and offers a device restart (Type 8, nickname kept) so the node reloads its configuration.

* **Decision Matrix:** Viewer and editor for the node's internal Decision Matrix (DM), covering the standard Level I rows, the EXTENSION rows and the NEXT GENERATION rule set. Rows are edited in place (match by class/type, action and parameter) with a detail panel per row.

  <details>
  <summary>📷 View Decision Matrix (click to expand)</summary>
  <img src="./docs/images/dm_tab.png" alt="Decision Matrix" width="100%"><br>
  <img src="./docs/images/dm_ext.png" alt="Decision Matrix - extension rows" width="100%"><br>
  <img src="./docs/images/dm_ng.png" alt="Decision Matrix - NG rules" width="100%">
  </details>

> [!NOTE]
> EXTENSION and NEXT GENERATION rows are BlueAndi extensions of [vscp-arduino](https://github.com/BlueAndi/vscp-arduino), not part of the VSCP specification. Standard Level I rows follow the specification.

* **Remote Variables:** Interface for reading and writing standard VSCP remote variables (strings, integers, floats, booleans, date/time and blocks) stored directly in the device's memory, with inline editing and valuelist/bit widgets driven by the MDF.

  <details>
  <summary>📷 View Remote Variables (click to expand)</summary>
  <img src="./docs/images/remote_vars_tab.png" alt="Remote Variables" width="100%">
  </details>

* **Unit-aware measurements:** Measurement events are decoded with their VSCP unit and can be re-displayed in any convertible unit of the same type (a read-only selector in the Event Info panel; the table is generated from the official vscp-classes definitions).

  <details>
  <summary>📷 View Unit Selector (click to expand)</summary>
  <img src="./docs/images/unit_selector.png" alt="Unit selector" width="100%">
  </details>

* 🚧 **Files (Coming Soon):** As described in the VSCP documentation: 'This block contains information about files that are related to the module. Pictures, videos, firmware, drivers and manuals are currently defined file types. Setup is reserved for future use.'

* **Firmware Update:** Built-in tool for updating device firmware (Bootloader). Allows convenient uploading of new firmware versions in `*.bin` format directly via the CAN bus.

  <details>
  <summary>📷 View Update Panel (click to expand)</summary>
  <img src="./docs/images/firmware_update_1.png" alt="Firmware Update" width="100%"><br>
  <img src="./docs/images/firmware_update_2.png" alt="Firmware Update" width="100%">
  </details>

* **Local MDF Server (HTTP):** The application runs a local HTTP server in the background, enabling offline handling of [MDF (Module Description File)](https://grodansparadis.github.io/vscp-doc-spec/#/./vscp_module_description_file) files.
  * If a device reports a configuration file in the `vscp.local` domain (e.g., `http://vscp.local/device_module.mdf`), the program automatically looks for this file in the local `mdf` directory (located in the application folder).
  * This solution allows for full device configuration without external internet access – simply place the appropriate `.mdf` files (containing XML or JSON structure) in the `mdf` folder.

* **Message log tools:** the sniffer context menu saves the log to a file and loads a saved log back, and clears all or only the selected rows. Filtering supports node, class, type and priority, with "Hide All" to block everything without losing the configured rules.

* **Preferences:** `Settings` → `Preferences` sets the stale node timeout (seconds, 0 = never remove a node) and the sweep interval; nodes that stop sending heartbeats are marked and then removed.

## **Architecture**

The tool is layered: the GUI talks to the `vscp` codec/dictionary package, which talks to `phy/driver.py` (a thin python-can wrapper) and from there to the CAN adapter.

```mermaid
flowchart TB
    subgraph UI["GUI layer (customtkinter)"]
        APP["Application"]
        TABS["Tabs: registers, remote variables, decision matrix"]
        PANELS["Panels: left, right"]
    end
    subgraph CODEC["Protocol layer (no Tk)"]
        DICT["dictionary: class/type lookup + decoding"]
        UNITS["units: conversion"]
        DM["dm_codec: DM std/EXT/NG"]
        RV["remote_vars: typed variables"]
        TOOLS["tools: scan, register r/w, firmware"]
    end
    subgraph TRANSPORT["Transport"]
        PHY["phy/driver.py (python-can)"]
        CANBUS["CAN adapter"]
    end
    APP --> TABS
    TABS --> DICT
    TABS --> DM
    TABS --> RV
    PANELS --> TOOLS
    TOOLS --> PHY
    DICT --> UNITS
    PHY --> CANBUS
```

All diagrams (rendered): [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md).

## **HIL harness**

`hil/` is a test harness and virtual device toolkit: it drives a real or virtual VSCP node over CAN, so panels, actuators, registers and firmware uploads can be exercised without a soldering iron. It is a test-only package (not for production) and it uses the toolbox code (`phy`, `vscp`, `gui.common`).

```mermaid
flowchart LR
    SESS["Session<br/>CAN + asyncio"] --> NODE["Node<br/>register r/w, CONTROL,<br/>INFORMATION wait"]
    SCEN["YAML scenario"] --> NODE
    NODE --> PHY["phy/driver.py"]
    PHY --> BUS["CAN bus"]
    VN["VirtualNode<br/>(own python-can bus)"] --> BUS
    DEV["devices: relay, dimmer,<br/>shutter, LEDs, button"] --> VN
    HMAP["hardware map + JSON store"] --> DEV
```

Example (panel regression over a scenario file):

```text
HIL: scenario 'feedback timeout' panel=0x01 bitrate=100000
  [PASS] probe: 0x01 answered
  [PASS] read: FEEDBACK_TIMEOUT = 100
  [PASS] register_eq: FEEDBACK_TIMEOUT == 100 (1.02s)
HIL: 3/3 passed in 2.4s
```

Launchers (each has its own header with `Usage`): `hil/vpanel.py` (virtual panel with an optional Tk window), `hil/vdm.py`, `hil/vactuator.py`, `hil/vbootloader.py`, `hil/vremote_vars.py`, `hil/run.py` (scenario runner), `hil/sniff.py`.

### Example: CAN Touch Switch virtual panel (`vpanel`)

`hil/vpanel.py` is the reference example of a full product twin: a YAML
composition (`hil/panels/touch_2btn.yaml`) plus a thin product layer
(`hil/products/touch_switch/`) built on the generic `hil/virtual/` toolkit.
It announces itself as a VSCP node on the bus, so the ToolBox can scan it,
edit registers live, send events and upload firmware.

```bash
.venv\Scripts\python.exe hil/vpanel.py --config hil/panels/touch_2btn.yaml
```

The Tk window mirrors two buttons, LEDs, relays, Day/Night modes and the
LED palette legend. The `Temp [°C/°F]` entry + `Set` (or Enter) follows the
panel `TEMP_UNIT` bit (0 = °C, 1 = °F); the value is converted to physical
Celsius for the simulated sensor, and crossing the configured threshold
(registers 0x18/0x19, default 65 °C) runs the normal 1 Hz alarm/hysteresis
path and shows `ALARM`. Kelvin is not a register option — it is the
internal sensor base and the fixed VSCP MEASUREZONE payload unit (0.1 K),
while the ToolBox event viewer can display measurements in K/C/F.
ToolBox firmware upload is handled by the attached virtual bootloader
(2 KiB × 54 blocks, RAM image), so the complete workflow can be exercised
without hardware. During upload the simulated LED 1 shows the same
bootloader activity signal as the panel (`blEnableLamp` → ACTION colour:
on after ENTER, toggled per data chunk). YAML `gui:` controls the fixed
window size, scrollbar and theme; the `registers:` section seeds demo
wiring without overwriting persisted ToolBox edits.

<p><img src="./docs/images/vpanel.png" alt="HIL virtual panel (vpanel)" width="360"></p>

Detailed docs: [hil/README.md](./hil/README.md), [hil/virtual/README.md](./hil/virtual/README.md).

## **Supported Hardware**

VSCP4CANToolBox uses system libraries and `python-can`, officially supporting the following interfaces:

* **Peak-System (PCAN):** Full support for PCAN-USB adapters.
* **SocketCAN (Linux):** Native support on Linux systems.
* **gs_usb (Windows):** Support for devices (e.g., CandleLight, CANable, UCAN) using the `gs_usb` driver.
* **slcan:** Support for adapters operating in serial mode (e.g., USBtin, CANable in slcan mode).

## **gs_usb Configuration (Windows)**

To use `gs_usb` type adapters (e.g., CandleLight, UCAN) on Windows, it is necessary to install the **libusb-win32** driver using the Zadig tool. Without this step, Windows will not recognize the device correctly for the `python-can` library.

1. Download [Zadig](https://zadig.akeo.ie/).
2. Connect the CAN adapter to the USB port.
3. Run Zadig.
4. From the menu, select `Options` -> `List All Devices`.
5. Select your device from the list (e.g., "UCAN USB to CAN adapter").
6. In the target driver field (to the right of the green arrow), select **libusb-win32**.
7. Click the **Replace Driver** (or *Install Driver*) button.

> ![Zadig Configuration](./docs/images/zadig_winusb.png)
> <br>    *Changing driver to libusb-win32 for gs_usb support on Windows.*

## **Requirements**

To run the software, you need:

* **Python 3.10** or newer.
* Operating system: Windows, Linux, or macOS.

## **Installation**

### 1. Cloning the Repository

Download the source code to your computer:

```bash
git clone https://github.com/michpro/VSCP4CANToolBox.git
cd VSCP4CANToolBox
```

### 2. Automatic Installation (Recommended)

The project includes scripts that automatically create a virtual environment (`.venv`) and install the required dependencies from `requirements.txt`.

**Windows:**
Run the `install.bat` file (double-click or via command line).
```cmd
install.bat
```

**Linux / macOS:**
Grant execution permissions and run the `install.sh` script.
```bash
chmod +x install.sh
./install.sh
```

### 3. Manual Installation (Alternative)

If the automatic scripts do not work in your environment, follow these steps:

1. Create a virtual environment:
   ```bash
   python -m venv .venv
   ```
2. Activate the environment:
   * Windows: `.\.venv\Scripts\activate`
   * Linux: `source .venv/bin/activate`
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## **Running**

To run the application, use the dedicated startup scripts which automatically use the configured virtual environment.

**Windows:**
Run the `VSCP4CANToolBox.bat` file.

**Linux / macOS:**
*don't forget to give execution permissions to the file: chmod +x VSCP4CANToolBox.sh*

If you are using the SocketCAN interface:
```bash
# check if you have the can0 interface available: ip link show
sudo ip link set can0 type can bitrate <bitrate_value>
sudo ip link set can0 up
```

Finally run the `VSCP4CANToolBox.sh` script.
```bash
./VSCP4CANToolBox.sh
```

## **Quick Start**

1. Connect the CAN adapter to your computer.
2. Launch the application using the startup script.
3. In the settings, select the interface type (e.g., `socketcan` or `slcan`) and channel (e.g., `can0` or `COM3`).
4. Click **Connect**.
5. You should see frames flowing in the main window.

## **Troubleshooting**

**`ModuleNotFoundError` despite installation**
* Ensure you are running the program via the `VSCP4CANToolBox.bat/sh` scripts, which utilize the correct `.venv` virtual environment.

**Display issues (DPI scaling)**
* CustomTkinter usually handles scaling well, but if the window appears blurry on Windows, check the DPI settings in the properties of the `python.exe` file or set scaling in the code: `customtkinter.set_widget_scaling(1.0)`.

**No access to CAN device (Linux)**
* Ensure the interface is up: `sudo ip link set up can0 type can bitrate 125000`.

## **Contributing**

We welcome bug reports and feature suggestions (Pull Requests).

## **License**

Copyright © 2024-2026 Michal Protasowicki

This project is licensed under the MIT License.

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

---
Author: [Michał Protasowicki](https://github.com/michpro)

VSCP Homepage: [https://www.vscp.org](https://www.vscp.org)

## **Support**
If You find my projects interesting and You wanted to support my work, You can give me a cup of coffee or a keg of beer :) ... or at least give this project a star ⭐

[![PayPal Direct](https://badgen.net/badge/icon/Support%20me%20by%20PayPal?icon=kofi&label&scale=1.5&color=blue)](https://www.paypal.me/michpro)&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;[![ko-fi](https://badgen.net/badge/icon/Support%20me%20on%20Ko-fi?icon=kofi&label&scale=1.5&color=red)](https://ko-fi.com/F1F24CEW1)
