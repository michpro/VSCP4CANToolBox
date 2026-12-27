# Architecture

Diagrams of VSCP4CANToolBox and its HIL harness. Each diagram is embedded
below (GitHub renders Mermaid) and kept as a source file in
[docs/diagrams](./diagrams) for editing.

---

## 1. ToolBox layers

The GUI talks to the `vscp` codec/dictionary package, which talks to
`phy/driver.py` (a thin python-can wrapper) and from there to the CAN adapter.

```mermaid
flowchart TB
    subgraph UI["GUI layer (customtkinter)"]
        APP["gui/application.py<br/>Application"]
        TABS["Tabs<br/>tab_registers · tab_remote_vars · tab_dm"]
        BASE["gui/tab_base.py<br/>ConfigTabBase scaffold"]
        PANELS["Panels<br/>panel_left · panel_right"]
    end
    subgraph CODEC["Protocol layer (no Tk)"]
        DICT["vscp/dictionary.py<br/>class/type lookup + decoding"]
        UNITS["vscp/units.py<br/>unit conversion"]
        DM["vscp/dm_codec.py<br/>DM std/EXT/NG"]
        RV["vscp/remote_vars.py<br/>typed variables"]
        MSG["vscp/message.py<br/>CAN id <-> VSCP"]
        TOOLS["vscp/tools.py<br/>node scan, register r/w,<br/>firmware upload"]
    end
    subgraph TRANSPORT["Transport"]
        PHY["phy/driver.py<br/>python-can wrapper"]
        CANBUS["CAN adapter<br/>PCAN · gs_usb · slcan · socketcan"]
    end
    APP --> TABS
    TABS --> BASE
    TABS --> PANELS
    BASE --> DICT
    BASE --> UNITS
    TABS --> DM
    TABS --> RV
    TOOLS --> MSG
    MSG --> DICT
    DICT --> UNITS
    PANELS --> TOOLS
    TOOLS --> PHY
    PHY --> CANBUS
```

Source: [tool_architecture.mmd](./diagrams/tool_architecture.mmd)

---

## 2. Decision Matrix variants

Standard Level I rows follow the VSCP specification. EXTENSION and
NEXT GENERATION are BlueAndi extensions of vscp-arduino, not part of the
specification.

```mermaid
flowchart LR
    STD["Standard Level I row<br/>8 bytes<br/>oaddr · flags · classMask/Filter ·<br/>typeMask/Filter · action · actionPar<br/>VSCP specification"]
    EXT["EXTENSION row<br/>+8 bytes in a second area<br/>std action == 0xFF<br/>BlueAndi vscp-dm.h"]
    NG["NEXT GENERATION rule<br/>binary rule set on its own page<br/>[ruleCnt][size][action][cond...]<br/>BlueAndi vscp_dm_ng.h"]
    INFO["GET_MATRIX_INFO<br/>Type 33 -> Type 34<br/>rows · offset · page"]
    MDF["MDF dm section<br/>dmatrix start-page/offset/rowcount<br/>+ dm-ng page/size"]
    INFO --> STD
    STD -->|"any row action == 0xFF"| EXT
    MDF --> NG
    STD -.->|"shared row transport"| EXT
```

Source: [dm_variants.mmd](./diagrams/dm_variants.mmd)

---

## 3. Frame data flow

What happens to one CAN frame from the adapter to the event panel.

```mermaid
sequenceDiagram
    participant AD as CAN adapter
    participant PHY as phy/driver.py
    participant CB as vscp.Callback
    participant MSG as vscp/message.py
    participant D as vscp/dictionary.py
    participant UI as gui/panel_right.py
    participant DM as gui/tab_dm.py
    AD->>PHY: raw CAN frame
    PHY->>CB: can.Notifier delivers Message
    CB->>MSG: parse_id(arbitration_id)
    MSG->>D: class_name / type_name / priority_name
    D-->>MSG: human names
    CB->>UI: message_dispatcher(msg)
    UI->>D: parse_data(class, type, data)
    D->>D: unit conversion (vscp/units.py)
    D-->>UI: [description, value] rows
    DM->>PHY: extended_page_read/write_register
    PHY->>AD: CAN frames
```

Source: [data_flow.mmd](./diagrams/data_flow.mmd)

---

## 4. HIL harness

`hil/` drives a real or virtual VSCP node over CAN. The ToolBox session uses
`phy/driver.py`; the virtual node owns its own python-can bus on the same
channel, so both sides see the same frames.

Layers keep the virtual toolkit product-agnostic: `hil/virtual/` contains
the generic VSCP simulation (VirtualNode, Device/Event contract, Store,
Junction, AlarmManager, BusOffMonitor, HardwareMap base, generic devices,
dashboard/GUI helpers) and the open composition toolkit for new twins:
semantic `FeedbackPort` (`feedback.py`), generic input controllers
(`DimmerController`/`ShutterController`), multi-channel `ActuatorBank`
(mixed relay/dimmer/shutter outputs with an output budget and routing hook),
`ModuleNode` (buttons + controllers + outputs + indicator/local mirroring)
and the shared CONTROL name registry. Product-specific code lives in
`hil/products/<product>/` — for the CAN Touch Switch: `PanelNode`,
`PanelLeds`, thin `PanelDimmer`/`PanelShutter` adapters and `PanelFeedback`,
`PanelTemperature`, `PanelFactoryTest`, `TouchSwitch2BTNMap` and `PanelGui`;
it composes the generic blocks instead of modifying them.
`hil/profiles/<product>/` holds the product register/MDF snapshots (data
contract) and `hil/panels/` holds YAML compositions; launchers only wire
those layers together.

```mermaid
flowchart TB
    subgraph TOOLBOX["VSCP4CANToolBox (application)"]
        GUI["GUI layer<br/>gui/*"]
        VSCP["vscp package<br/>dictionary · message · tools"]
        PHY["phy/driver.py"]
    end

    subgraph HIL["hil/ harness (TEST ONLY)"]
        BOOT["hil/__init__.py<br/>bootstrap: libusb PATH +<br/>gui.common stub"]
        SESS["hil/core/session.py<br/>CAN session + asyncio loop"]
        NODE["hil/core/node.py<br/>register r/w, CONTROL,<br/>INFORMATION wait"]
        SCEN["hil/core/scenario.py<br/>YAML given/when/then"]
        VNODE["hil/virtual/node.py<br/>VirtualNode (own python-can bus)"]
        DEV["hil/virtual/ · generic toolkit<br/>relay · dimmer · shutter · LEDs ·<br/>controllers · ActuatorBank · ModuleNode · FeedbackPort"]
        BASE["hil/virtual/hardware_map.py<br/>generic HardwareMap base"]
        PROD["hil/products/touch_switch/<br/>product layer: PanelNode · PanelFeedback ·<br/>PanelGui · TouchSwitch2BTNMap"]
        STORE["hil/virtual/store.py<br/>JSON register store"]
        LAUNCH["launchers<br/>vpanel · vdm · vactuator ·<br/>vbootloader · vremote_vars"]
    end

    CANBUS["CAN bus (real or virtual channel)"]

    BOOT --> SESS
    SESS --> NODE
    SCEN --> NODE
    SESS --> PHY
    NODE --> VSCP
    GUI --> PHY
    PHY --> CANBUS
    VNODE --> CANBUS
    DEV --> VNODE
    BASE --> DEV
    PROD --> BASE
    PROD --> DEV
    PROD --> VNODE
    STORE --> DEV
    LAUNCH --> VNODE
    LAUNCH --> DEV
    LAUNCH --> PROD
```

Source: [hil_architecture.mmd](./diagrams/hil_architecture.mmd)
