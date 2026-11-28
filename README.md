<div align="center">

# ❄️ Forecast-Driven Snow-Melt Controller

**Heating outdoor steps, porch and terrace *before* the snow arrives — not after.**

[![Python](https://img.shields.io/badge/python-3.8%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![No API key](https://img.shields.io/badge/weather%20API-no%20key%20needed-brightgreen)](https://open-meteo.com/)

*[Русская версия →](README.ru.md)*

</div>

---

> **UI language:** the console UI is English by default — `--lang ru` switches it to Russian.
> Code comments and the detailed documentation below are in Russian; PRs with translations are welcome.

## The problem

Every commercial snow-melt controller on the market works the same way: a moisture
sensor in the slab sees snow, and *then* the heating turns on. By that moment the
steps are already covered, the porch is already icy and someone has already slipped.

This project turns the order around. It reads a **weather forecast**, decides that
snow is coming, and switches the heating on **an hour in advance**. Then it keeps the
surface warm while the snow falls, and for an hour afterwards — longer if the
temperature is about to drop once the snow is over.

```
forecast says snow at 09:00  ──►  heating ON at 08:00
snow falls 09:00–14:00        ──►  heating stays ON
snow over, still around 0 °C  ──►  tail: ON until 15:00
clear sky, −5 °C, no snow     ──►  OFF
```

## Why not just a snow sensor?

| | Sensor-based (commercial) | Forecast-based (this) |
|---|---|---|
| Starts heating | when snow is **already** on the surface | **60 min before** it arrives |
| Steps in the first hour | covered, slippery | dry and warm |
| Energy | heats on demand only | heats a bit longer, but never wastes a cycle |
| Cost | $$$ (controller + sensor + installation) | ~0 if you already have a Tuya relay |

The forecast is not a replacement for a sensor — it is what lets you start *early*.
A real installation can use both: the forecast for the pre-heat, a sensor for the
fallback.

## How it works

```
                 ┌──────────────────────────────────────────────┐
                 │            every 5 minutes                    │
                 └──────────────────┬───────────────────────────┘
                                    ▼
        ┌──────────────┐   ┌──────────────────┐   ┌─────────────────┐
        │  Open-Meteo  │──►│  decision engine │──►│  Tuya relays    │
        │  3-day       │   │                  │   │  (local LAN)    │
        │  forecast    │   │  lead / tail /   │   │                 │
        └──────────────┘   │  cool-drop rule  │   └────────┬────────┘
                           └──────────────────┘            │
                                    ▲                      ▼
                           ┌────────┴─────────┐   ┌─────────────────┐
                           │  energy meter    │   │  steps, porch,  │
                           │  (Tuya breaker)  │   │  terrace        │
                           └──────────────────┘   └─────────────────┘
```

* The forecast is fetched from [Open-Meteo](https://open-meteo.com/) — **no API key,
  no registration, free for non-commercial use.**
* Devices are controlled over the **local network** with
  [tinytuya](https://github.com/jasonacox/tinytuya) — no cloud round-trip for switching.
* Every cycle is written to a CSV log, so you can see *why* the heating was on.

![Architecture](images/architecture.svg)

## Features

- ❄️ **Forecast-driven pre-heating** — configurable lead time (default 60 min)
- 🔥 **Tail heating** — keeps warming after the snow stops (default 3 h, up to 6 h
  in transitional weather)
- 🧠 **Cool-drop rule** — if the temperature drops 3 °C after the snow, the tail is
  extended (ice forms in that window)
- ⚡ **Load control** — reads the energy meter of a Tuya breaker and logs kWh per cycle
- 🧪 **Dry-run mode** — decide and print without touching a single relay
- 🩺 **Health check** — verifies every device is reachable before you rely on it
- 🪵 **CSV log** — one line per cycle: time, state, relays, temperature, reason
- 🖥️ **Runs anywhere** — Windows, Linux, Raspberry Pi; a single Python file

## Quick start

```bash
pip install tinytuya

# 1. get your device keys once (needs a free Tuya IoT project)
python -m tinytuya wizard

# 2. copy the example config and edit it
cp devices.example.json devices.json

# 3. see what it would do, without switching anything
python snow_heater.py --dry-run          # English UI
python snow_heater.py --dry-run --lang ru   # Russian UI

# 4. check that all devices answer
python snow_heater.py --check

# 5. go live
python snow_heater.py --loop 300 --live
```

Configuration lives in the `CONFIG` block at the top of `snow_heater.py`:
coordinates, lead/tail times, temperature thresholds, device list.

## What it looks like

```
======================================================================
  SNOW-MELT BY FORECAST   25.11.2026 12:43   [LIVE]
======================================================================
  Now: -0.1 °C   precip 0.3 mm   snow 0.21 cm
  State: SNOWING  snow until 14:00

  device       relay  mode     temp
  Steps        ON     manual   -1.2 °C
  Porch        ON     manual    2.1 °C
  Terrace      ON     manual    1.8 °C

  Next snow: 25.11 09:00 → 14:00
  Heat:      25.11 08:00 → 25.11 17:00

  Timeline 24 h   . idle   * snow   # heating
   #####......#############
   ^ now
```

One screen, one decision, and a log line explaining *why* — that is the whole interface.

## Real deployment

This runs in a house in Irkutsk, Siberia (52.31 N, 104.28 E) since November 2026.
Three zones: outdoor steps with under-surface heating cable, porch, terrace.
Devices: three Tuya thermostats, one Tuya breaker with an energy meter.

One winter evening, logged by the script itself:

```
2026-11-22 10:03  SNOWING  — forecast saw snow, 3 zones switched ON
2026-11-22 16:02  TAIL     — snow over, holding for the cool-down
2026-11-22 19:03  IDLE     — all relays OFF, 4 °C above freezing
```

Full log, season statistics and energy numbers: **[docs/results.md](docs/results.md)**.

## Hardware

Any Tuya-compatible thermostat with a relay works. The reference build:

| Part | Note |
|---|---|
| Tuya 4-TH thermostat ×3 | temperature + relay, `DP1` relay / `DP4` mode / `DP6` temp |
| Tuya breaker with metering | 3-channel, kWh counter on `DP1` |
| Heating cable | under the steps / porch / terrace surface |

No hub, no cloud subscription. See **[docs/hardware.md](docs/hardware.md)**.

## Photos

Heated steps stay dry while everything around is covered:

| | |
|---|---|
| ![Steps after snowfall](images/steps.jpg) | ![Porch](images/porch.jpg) |
| *Steps after a snowfall* | *Porch, same morning* |

| ![Terrace](images/terrace.jpg) |
|---|
| *Terrace — the same tile, different screed thickness* |

> Photos live in `images/` — see [images/README.md](images/README.md) for the shot list.

## Measuring the real surface temperature

The thermostat sensor sits **inside the screed**, not on the tile. Controlling
by it directly means guessing.

We measured the actual surface with a thermal camera (Mastfuyi FY12) and found
that the gap is **not a constant** — it depends on the zone and on the air
temperature:

| Zone | Sensor (screed) | Surface (thermal) | Δ |
|---|---|---|---|
| Porch | 1.8 °C | 1.3 °C | −0.5 |
| Terrace | 3.0 °C | 9.6 °C | **+6.6** |
| Steps | 5.7 °C | 3.6 °C | −2.1 |

Air: −2.6 °C, relays on.

The terrace is the interesting one: a thin screed means low thermal mass, so
the surface runs hot while the sensor barely moves — and swings 11 °C when the
relay goes off.

So the script estimates the surface as

```
T_surface = T_sensor − k × (T_sensor − T_air)
```

with a per-zone coefficient `k` (see `calibration.json`), and switches the relay
by the **estimated surface**, not by the raw sensor.

The thermal images also show why the surface is uneven — the heating cable has
too wide a spacing for outdoor use, so the cable lines read 7–10 °C while the
gaps between them stay at 1–3 °C.

| Steps, heating | Porch, heating |
|---|---|
| ![Steps thermal](images/thermal-steps-heating.png) | ![Porch thermal](images/thermal-porch-heating.png) |

Full write-up, methodology and caveats: **[docs/thermal.md](docs/thermal.md)**.
> The diagram above is [images/architecture.svg](images/architecture.svg).

## Repository layout

```
snow_heater.py             the whole program — one file
devices.example.json       device template (copy to devices.json)
calibration.example.json   per-zone surface correction (copy to calibration.json)
docs/hardware.md           what to buy and how to wire it
docs/results.md            real logs, season statistics, energy
docs/thermal.md            surface-vs-sensor research, thermal camera data
images/                    diagrams, photos, thermal images
```

## Limitations and honest notes

- A forecast is a forecast. The script reacts to a *change* in the forecast, so a
  wrong forecast means a wasted heating cycle — not a dangerous one. That trade-off
  is deliberate: it is always safer to heat when not needed than not to heat when it
  is needed.
- Snow can be forecast but land 30 km away. The script uses one point; if your area
  is very heterogeneous, add a local sensor as a second trigger.
- Tuya devices occasionally hang and need a power cycle. The script logs unreachable
  devices but cannot reboot them — a smart breaker in front of the thermostat solves
  that (and is the next planned feature).

## License

MIT — do whatever you want, no warranty. See [LICENSE](LICENSE).
