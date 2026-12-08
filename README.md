# 🚗 Virtual Automotive ECU Lab (VAEC)

[![CI](https://github.com/attaouilyounes10-tech/Virtual-Automotive-ECU-Lab/actions/workflows/ci.yml/badge.svg)](https://github.com/attaouilyounes10-tech/Virtual-Automotive-ECU-Lab/actions/workflows/ci.yml)

A full-stack automotive lab that turns an imported **dashcam video** into live CAN bus activity — no physical hardware required.

The dashcam video is the single data source: YOLOv8 perception estimates speed, lead distance and collision risk, then drives the virtual **CAN (Controller Area Network)** bus, the embedded ECUs (ADAS, VCU, Dashboard) and the actuators. A React dashboard shows the perception, the CAN frames and the live telemetry. The vehicle dynamics model remains in the backend for the VCU, but it is no longer exposed as a data source in the UI.

---

## ✨ Features

- **Dashcam video as the single data source** — import a sequence; YOLOv8 perception computes speed, lead distance, TTC and collision risk, with risk episodes you can jump to and a flag when the speed is only interpolated
- **Virtual CAN Bus** — software pub/sub bus with 1000-frame history, thread-safe, DBC-encoded
- **Four simulated ECUs**
  - **ADAS_ECU** — FCW (Forward Collision Warning) and AEB (Autonomous Emergency Braking) driven by the perceived risk
  - **VCU** — vehicle speed/acceleration/braking dynamics (kept as a backend model)
  - **Dashboard_ECU** — alert aggregation and display
  - **Diagnostic_ECU** — bus supervision and `SYSTEM_DIAGNOSTICS` (0x700)
- **DBC support** — signal encoding/decoding via `cantools` and `vael_can.dbc`
- **Real-time WebSocket streaming** — 2 Hz telemetry broadcast to all connected clients
- **FastAPI REST API** — media/vision, telemetry, CAN frames and ECU endpoints (the simulation API remains available backend-side)
- **React dashboard** — architecture schema, dashcam panel, live charts, CAN frame analyzer, ECU monitoring, diagnostics and read-only API validation

---

## 🏗️ Architecture

```
┌────────────────────────────────────────────────────────┐
│                     React Frontend                     │
│   Overview · ECU Monitor · CAN Analyzer                │
│   Diagnostics · Test & Validation                      │
└────────────┬──────────────────────────────┬────────────┘
             │ REST /api/*                  │ WS /api/ws/live
┌────────────▼──────────────────────────────▼────────────┐
│                    FastAPI Backend                     │
│  /api/media/*   /api/vision/*   /api/telemetry         │
│  /api/can/*     /api/ecus/*     /api/health            │
└────────────┬───────────────────────────────────────────┘
             │
┌────────────▼───────────────────────────────────────────┐
│          Vidéo dashcam importée (source unique)        │
│   Perception YOLOv8 · vitesse · distance · TTC         │
└────────────┬───────────────────────────────────────────┘
             │ perceived signals
┌────────────▼───────────────────────────────────────────┐
│  SimulationEngine · ADAS_ECU · VCU (dynamique)         │
│  Dashboard_ECU                                         │
└────────────┬───────────────────────────────────────────┘
             │
       CANBus (pub/sub)
             │
       vael_can.dbc (cantools)
             │
       Actionneur (frein · moteur)
```

---

## 📡 CAN Messages (vael_can.dbc)

| CAN ID | Name | Sender | Key Signals |
|--------|------|--------|-------------|
| 0x100 | ADAS_STATUS | ADAS_ECU | Obstacle_Distance_m, Collision_Risk_Level, FCW_Active, AEB_Active |
| 0x101 | COLLISION_WARNING | ADAS_ECU | Warning_Level, Time_To_Collision_s |
| 0x200 | VEHICLE_STATUS | VCU | Vehicle_Speed_kmh, Acceleration_mps2, Brake_Pressure_Bar |
| 0x201 | BRAKE_COMMAND | ADAS→VCU | Brake_Request, Brake_Force_N |
| 0x300 | DASHBOARD_ALERT | Dashboard_ECU | Alert_Type, Alert_Level |
| 0x700 | SYSTEM_DIAGNOSTICS | Diagnostic_ECU | ECU_ID, Error_Code |

`BRAKE_COMMAND` is declared with `ADAS_ECU` as sender in `vael_can.dbc` (published by the ADAS ECU during AEB and consumed by the VCU).

---

## 🚀 Quick Start

### Prerequisites

- Python 3.12+
- Node.js 18+
- npm 9+

### 1. Backend

```powershell
# From project root — create and activate venv
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies (includes cantools)
pip install -r requirements.txt

# Start backend
.\scripts\start_backend.ps1
# OR directly:
uvicorn backend.app.main:app --reload --port 8000
```

Backend runs at **http://localhost:8000**  
Swagger UI: **http://localhost:8000/api/docs**

#### Analyse hors serveur

Le serveur n'analyse jamais une vidéo : cinq minutes de YOLO dans le processus
FastAPI monopoliseraient le CPU et les autres routes répondraient lentement.
Sans cache utilisable, `/api/vision/timeline` répond `202 analysis_required`
avec la commande à exécuter (le panneau dashcam l'affiche). L'analyse tourne
dans un processus séparé et écrit le cache que le serveur recharge.

La réponse 202 précise aussi `reason` : `missing` (aucun cache), `outdated`
(format incomplet : identité de la vidéo ou validité de vitesse absente),
`video_changed` (fichier remplacé sous le même nom), `source_changed`,
`config_changed` (réglages de perception modifiés), `invalid` ou
`unreadable`. Le panneau adapte son message.

Pendant l'analyse, la CLI publie son avancement dans `<cache>.progress` :
`/api/vision/cache` le renvoie sous `analysis` (`progress` et `stage` —
`model`, `detect`, `speed` ou `write`) et le panneau affiche une barre avec
l'étape en cours. Le fichier est réécrit par un battement toutes les cinq
secondes, même quand le pourcentage ne bouge pas : charger le modèle ou
estimer la vitesse ne doit pas faire disparaître la barre. Une analyse
réussie efface le fichier ; un échec y laisse `stage: "failed"` et `error`,
que le panneau affiche avec la cause. La progression est ignorée au-delà de
30 s, un échec au-delà de 5 min.

#### Validité de la vitesse

La vitesse est estimée par la période des bandes de voie, fenêtre par
fenêtre. `np.interp` comble les fenêtres manquantes et extrapole aux
extrémités : sans contrôle, une valeur interpolée serait présentée comme une
mesure. Chaque trame du cache porte donc `speed_valid`, faux quand aucune
fenêtre mesurée n'est à moins de 2,5 s ou quand la trame sort de la plage
mesurée. La valeur de repli reste 90 km/h, mais le panneau affiche « Vitesse
estimée peu fiable » tant que la trame courante n'est pas valide. Côté
pilotage, `/vision/sync` conserve la dernière vitesse valide au lieu
d'appliquer une interpolation, et publie `speed_valid` / `speed_held` dans la
télémétrie. Un cache sans ce champ est `outdated` : `--all` le régénère.

#### Événements de risque

Le panneau calcule l'index depuis les trames déjà chargées, sans requête ni
régénération : un épisode regroupe les trames `risk >= 2` séparées de 1,5 s au
plus, et un pic isolé d'une seule trame est ignoré. Seuls les épisodes avec
freinage (premier `aeb`) sont affichés comme boutons ; un clic démarre la
lecture deux secondes avant ce premier AEB. Les alertes sans freinage sont
résumées par un compteur.

```powershell
.\.venv\Scripts\python.exe -m backend.app.vision.cli media/nuit-f36634a83a.mp4
# nom de fichier seul : cherché dans media/
.\.venv\Scripts\python.exe -m backend.app.vision.cli nuit-f36634a83a.mp4
# toutes les vidéos dont le cache manque ou ne correspond plus :
.\.venv\Scripts\python.exe -m backend.app.vision.cli --all
```

### 2. Frontend

```powershell
# In a new terminal
.\scripts\start_frontend.ps1
# OR directly:
cd frontend
npm install
npm run dev
```

Frontend runs at **http://localhost:5173**

### 3. Run Tests

The test tooling lives in `requirements-dev.txt` (it also installs the runtime
dependencies).

```powershell
pip install -r requirements-dev.txt
.\scripts\run_tests.ps1
# OR directly:
pytest backend/tests/ -v --cov=backend/app --cov-report=term-missing
```

---

## 🪝 Git Hooks

The shared pre-push guard lives in `.githooks/pre-push` and must be tracked with mode `100755`. After cloning, enable it once:

```bash
./scripts/install-hooks.sh
```

The installer sets `core.hooksPath=.githooks`, makes the hook executable, and verifies both its executable bit and Git mode. Setting `core.hooksPath=.githooks` replaces the default `.git/hooks` location for this clone, so hooks placed there are no longer used once the installer runs. The hook blocks private-key headers (PKCS#8, RSA, EC, OpenSSH, DSA) before objects leave the clone.

Limitation: `git push --no-verify` bypasses local hooks. The guard does not replace GitHub Secret Scanning or Push Protection.

---

## 📁 Project Structure

```
Virtual-Automotive-ECU-Lab/
├── backend/
│   ├── app/
│   │   ├── canbus/          # CAN bus core (CANBus, CANFrame, DBC loader, filters)
│   │   ├── ecus/            # ECU models (ADAS, VCU, Dashboard)
│   │   ├── simulation/      # SimulationEngine orchestrator (VCU dynamics kept backend-side)
│   │   ├── vision/          # Dashcam perception (YOLOv8, risk thresholds)
│   │   ├── routers/         # FastAPI routes (health, simulation, websocket, ecu, media, vision)
│   │   ├── api/             # Dependency injection (singleton engine)
│   │   ├── websocket_manager.py
│   │   └── main.py
│   ├── dbc/
│   │   └── vael_can.dbc     # CAN database definition
│   └── tests/               # pytest test suite
├── frontend/
│   └── src/
│       ├── pages/           # Overview, Vehicle telemetry (direct URL), ECU, CAN, Diagnostics, Tests
│       ├── components/ui/   # DashcamPanel, CanArchitectureDiagram, MetricCard, Sidebar, TopBar
│       ├── hooks/           # useWebSocket
│       └── services/        # apiService, mediaService, visionService, telemetrySocket, websocketService
├── scripts/                 # PowerShell startup scripts
├── requirements.txt      # runtime dependencies
├── requirements-dev.txt  # runtime + test tooling
├── pytest.ini
└── README.md
```

---

## 🧪 API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/health` | Health check |
| GET | `/api/health/detailed` | Detailed health check |
| GET | `/api/status` | Engine and vision status |
| GET | `/api/telemetry` | Current vehicle telemetry |
| GET | `/api/can/frames?limit=100` | Recent CAN frames |
| GET | `/api/can/diagnostics` | Per-message counters, rate and bus load |
| POST | `/api/media/upload` | Import a dashcam video |
| GET | `/api/media/videos` | List available videos |
| GET | `/api/media/videos/{filename}` | Stream a video (HTTP Range) |
| GET | `/api/vision/config` | Active video and model state |
| POST | `/api/vision/config` | Select the active video |
| GET | `/api/vision/timeline` | Analysis timeline (202 + CLI command when the cache is missing) |
| POST | `/api/vision/sync` | Apply the frame at time `t` to the VCU/ADAS |
| POST | `/api/vision/mode` | Enable/disable perception-driven driving |
| POST | `/api/vision/analyze` | Drop the cached analysis and return the CLI command |
| POST | `/api/simulation/start` | Start simulation |
| POST | `/api/simulation/stop` | Stop simulation |
| POST | `/api/simulation/pause` | Pause simulation |
| POST | `/api/simulation/resume` | Resume simulation |
| POST | `/api/simulation/reset` | Reset simulation |
| POST | `/api/simulation/config` | Update parameters |
| GET | `/api/ecus/status` | Per-ECU status |
| GET | `/api/ecus/priority` | ECU priority view |
| GET | `/api/ecus/can/messages` | DBC message definitions |
| WS | `/api/ws/live` | Real-time telemetry stream (2 Hz) |

The `/api/simulation/*` endpoints stay available for backend tests, but the
frontend does not call them: dashcam media, vision, telemetry and CAN endpoints
are the only ones used by the UI.

---

## 🛠️ Tech Stack

**Backend:** Python 3.12 · FastAPI · Uvicorn · Pydantic v2 · cantools · OpenCV · threading  
**Frontend:** React 18 · TypeScript · Vite · Tailwind CSS · Recharts · Framer Motion · Axios  
**Testing:** pytest · pytest-asyncio · pytest-cov

---

## 📊 Vehicle Dynamics Model (backend)

The backend keeps its longitudinal dynamics model for the VCU. In the UI it is no longer a data source: speed, lead distance and risk applied to the VCU/ADAS come from dashcam perception. The model remains available through the simulation API for backend tests:

1. **Normal driving** — vehicle accelerates to target speed
2. **Obstacle approach** — obstacle at ~100m closing at -10 m/s
3. **FCW activation** — warning at ≤50m
4. **AEB activation** — emergency braking at ≤20m (ADAS → BRAKE_COMMAND → VCU)

---

## 📝 License

MIT — see [LICENSE](LICENSE). Free to use, modify, and share.

---

*Built with ❤️ to showcase dashcam perception, embedded systems, automotive protocols, and full-stack development.*
