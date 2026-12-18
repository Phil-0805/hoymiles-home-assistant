# C4 diagrams

These views describe [the current architecture](architecture.md).
Boxes name the runtime or code responsibility. Arrows name the interaction
initiated by the source. The [C4 model](https://c4model.com/diagrams) uses
increasing levels of detail to show the same system.

## Level 1 · System context

```mermaid
flowchart LR
    operator(["Person · HA user"])
    ha["Software system · Home Assistant<br/>with the Hoymiles Home integration"]
    cloud["External system · Hoymiles Cloud<br/>Account, station and device APIs"]

    operator -->|"Configures a station, views data and uses enabled controls"| ha
    ha -->|"Authenticates, reads measurements and sends eligible Home commands"| cloud
```

The Hoymiles Cloud handles communication with the station equipment. The
integration's external interface here is the cloud API.

## Level 2 · Containers

```mermaid
flowchart LR
    operator(["Person · HA user"])

    subgraph system["Software system · Home Assistant"]
        ui["Container · HA frontend<br/>Browser application"]
        core["Container · HA Core<br/>Python process hosting the integration"]
    end

    cloud["External system · Hoymiles Cloud"]

    operator -->|"Configures, monitors and operates"| ui
    ui -->|"Configuration, entity state and service calls"| core
    core -->|"Hoymiles HTTPS requests from the integration"| cloud
```

Core owns configuration, registries and local persistence. HACS installs the
integration into Core. Each setup entry has a station coordinator in that
process, regardless of account profile.

## Level 3 · Integration components inside HA Core

```mermaid
flowchart TB
    ha["HA Core runtime and frontend interface"]
    cloud["External system · Hoymiles Cloud"]

    subgraph integration["Hoymiles Home integration · In-process components"]
        setup["Setup and lifecycle<br/>config_flow.py · __init__.py"]
        entities["HA entities and diagnostics<br/>sensor.py · control platforms · diagnostics.py"]
        coordinator["Station coordinator<br/>coordinator.py"]
        processors["Telemetry and energy interpretation<br/>telemetry.py · energy.py · inverter.py"]
        pollers["Background telemetry<br/>module_polling.py · battery_telemetry.py"]
        settings["Home settings and command managers<br/>device_settings.py · output_power.py · sleep_controls.py"]
        api["Cloud client and station protocol selection<br/>api.py"]
        commands["Home cutoff protocol and station job polling<br/>home_commands.py"]
        enduser["Enduser payload normalization<br/>enduser.py"]
        transport["Account session, pacing and cloud diagnostics<br/>cloud_runtime.py · cloud_logging.py · security.py"]

        setup -->|"Creates and starts"| coordinator
        setup -->|"Validates account and station"| api
        entities -->|"Reads station state and invokes mode or reserve operations"| coordinator
        entities -->|"Invokes available Home controls"| settings
        coordinator -->|"Interprets readings and accumulates energy"| processors
        coordinator -->|"Schedules background reads"| pollers
        coordinator -->|"Schedules settings reads and owns their lifecycle"| settings
        coordinator -->|"Reads Live and totals, handles mode and reserve"| api
        pollers -->|"Reads charts and battery temperatures"| api
        settings -->|"Reads settings and sends eligible commands"| api
        api -->|"Runs cutoff commands and mobile station status polling"| commands
        api -->|"Normalizes Enduser Live and totals"| enduser
        api -->|"Uses request budget, validation and diagnostics"| transport
    end

    ha -->|"Loads the entry and platforms"| setup
    ha -->|"Requests state, diagnostics and controls"| entities
    api -->|"Sends HTTPS requests"| cloud
```

The component view expands the integration inside the Core container. It
represents grouped responsibilities, so an arrow may summarize several calls.
For example, the Coordinator owns operating-mode and reserve writes and
`battery.py` handles their data rules. The device settings manager handles
charge/discharge cutoffs. The API client selects Installer routing, while
`enduser.py` is used for Enduser normalization.

## Runtime live refresh

```mermaid
sequenceDiagram
    participant HA as HA entities
    participant Coord as Coordinator
    participant API as Cloud client
    participant Cloud as Hoymiles Cloud

    Coord->>API: Request Live for the configured station
    opt Address missing or bounded recovery
        API->>Cloud: Look up a Live URI
        Cloud-->>API: Return the URI
    end
    API->>Cloud: Fetch Live using the selected profile
    Cloud-->>API: Return Live data or an Enduser wait reply
    opt Enduser profile
        API->>API: Normalize classification-specific payload
    end
    alt Usable sample
        API-->>Coord: Return Live telemetry
        Coord->>Coord: Update daily energy and schedule the next Live request
    else Enduser wait without measurements
        API-->>Coord: Return the wait interval and keep the Live URI
        Coord->>Coord: Honor the Live deadline and reset energy sample history
    end
    Coord->>Coord: Check when station totals and background reads are due
    Coord-->>HA: Notify listeners of updated station state
```

For partial startup, see [the recovery flow](setup-without-live-uri.md).
Coordinator updates during an active wait check totals and background reads
until the next Live request is due. See [request timing](api-request-timing.md).

## Runtime settings change

```mermaid
sequenceDiagram
    participant HA as HA control entity
    participant Owner as Feature owner
    participant API as Cloud client
    participant Cloud as Hoymiles Cloud

    HA->>Owner: Request an enabled Home setting
    Owner->>Owner: Acquire lock and validate permission and target
    Owner->>API: Read current settings
    API->>Cloud: Fetch settings or submit and poll a read job
    Cloud-->>API: Return current settings
    API-->>Owner: Return the validated state
    Owner->>Owner: Apply the change and recheck permission and target
    opt Change required
        Owner->>API: Send the verified setting once
        API->>Cloud: Submit write
        Cloud-->>API: Return response or job identifier
        opt Command endpoint requires job polling
            API->>Cloud: Read command status within its limit
            Cloud-->>API: Return job outcome
        end
        API-->>Owner: Report command outcome
        loop Bounded readback until match or failure
            Owner->>API: Request confirmation read
            API->>Cloud: Fetch settings
            Cloud-->>API: Return settings
            API-->>Owner: Return readback
        end
    end
    Owner-->>HA: Report confirmed result or error
```

This sequence covers ordinary settings. Sleep/wake verifies a fresh device tree
and confirms the cloud job outcome. That outcome gives no physical sleep-state
measurement. [Sleep/wake command](battery-sleep-wake.md)
