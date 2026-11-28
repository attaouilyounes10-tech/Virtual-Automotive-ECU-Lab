# Frontend VAEC (React + TypeScript + Vite)

## Aperçu

Cette interface web fournit une supervision en temps réel du laboratoire d'automobile virtuelle (VAEC) en utilisant le backend FastAPI et le WebSocket.

### Fonctionnalités principales

- **Vue d'ensemble** : Schéma d'architecture, vidéo dashcam, vitesse, accélération, distance obstacle, niveau de risque, alertes.
- **Télémétrie véhicule** : Page `/vehicle` conservée hors navigation, pilotée par la vidéo dashcam (aucun contrôle de simulation).
- **Monitoring ECU** : ADAS, VCU, ECU Dashboard — état et dernières activités.
- **Analyseur CAN** : Liste en direct des trames CAN (ID, data, DLC, horodatage).
- **Diagnostics** : Alertes collision, état AEB, état de lecture de la vidéo, erreurs API/WS.
- **Test & Validation** : Vérifications en lecture seule des endpoints API backend (santé, statut, télémétrie, bus CAN).

### Technologies utilisées

- **React 18** + **TypeScript**
- **Vite** (Build rapide + HMR)
- **Tailwind CSS** + **Framer Motion** (design sombre professionnel)
- **Recharts** (graphiques)
- **WebSocket natif** (`new WebSocket` vers `/api/ws/live`)
- **Lucide React** (icônes)
- **Vitest + React Testing Library** (tests)

### Structure des dossiers

```
frontend/
├── src/
│   ├── components/        # UI (DashcamPanel, CanArchitectureDiagram, MetricCard, Sidebar, TopBar)
│   ├── contexts/          # VideoSourceContext (vidéo chargée / en lecture)
│   ├── hooks/             # useWebSocket
│   ├── pages/             # 6 routes, dont /vehicle hors navigation
│   ├── services/          # apiService, mediaService, visionService, telemetrySocket, websocketService
│   ├── types/             # interfaces TypeScript
│   ├── App.tsx            # routage + layout
│   ├── main.tsx           # point d'entrée
│   ├── setupTests.ts      # configuration Vitest
│   └── index.css          # styles globaux
├── index.html
├── package.json
├── tailwind.config.js
├── tsconfig.json
├── vite.config.ts
├── vitest.config.ts
└── README.md
```

### Installation et démarrage rapide

#### Prérequis
- Node.js >= 18 (requis par Vite 5)
- npm (un `package-lock.json` est fourni)
- Cloner ce dépôt

#### Étapes

1. **Installer le backend** (si non déjà démarré)

```powershell
# Dans le terminal 1, depuis la racine du projet
.\scripts\start_backend.ps1
# ou directement :
uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

2. **Installer le frontend** (si non déjà installé)

```powershell
# Dans le terminal 2 (frontend)
cd C:\Projects\Virtual-Automotive-ECU-Lab\frontend
npm install
```

3. **Lancer le frontend**

```powershell
npm run dev -- --port 5173
```

4. **Ouvrir** `http://localhost:5173`

### Commandes utiles

| Commande | Action |
|----------|--------|
| `npm run dev` | Lancement en mode développement (HMR) |
| `npm run build` | Build de production (`dist/`) |
| `npm test` | Tests Vitest + React Testing Library |
| `npm run preview` | Prévisualisation du build statique |

### Adaptation à la production

- Le build produit `dist/`.
- Le backend FastAPI ne monte pas de fichiers statiques : en production, servir `dist/` avec un proxy inverse (nginx) et router `/api/*` et `/api/ws/live` vers le backend:8000.

### Source de données

La seule source de données de l'interface est la **vidéo dashcam importée** :

```
Vidéo dashcam → Perception → Bus CAN (DBC) → ECU → Actionneur
```

- Les vidéos sont importées et choisies via `/api/media/*` et `/api/vision/*`.
- La lecture de la vidéo pilote le VCU et l'ADAS ; le panneau Dashcam publie son état de lecture pour les autres pages.
- Le moteur de dynamique du véhicule reste disponible côté backend (VCU), mais il n'est plus exposé comme source ni piloté depuis l'interface.

### Schéma de données des pages

Toutes les données proviennent du backend FastAPI et du WebSocket `/api/ws/live`.

#### Vue d'ensemble
- Affiche le schéma d'architecture (source unique : vidéo dashcam).
- Appelle `/api/telemetry` au chargement, puis se connecte à `/api/ws/live` pour la télémétrie instantanée.
- Affiche des cartes de vitesse, accélération, obstacle, état AEB, FCW, risque.

#### Télémétrie véhicule (`/vehicle`)
- Page non listée dans la navigation, conservée pour un accès direct.
- Affiche le panneau Dashcam et la télémétrie pilotée par la vidéo (`/api/ws/live`).
- Aucun contrôle de simulation virtuelle.

#### Monitoring ECU
- Lit `/api/ecus/status`, `/api/ecus/priority` et `/api/ecus/can/messages` (DBC) → affiche ADAS, VCU, Dashboard.

#### Analyseur CAN
- `/api/can/frames?limit=300` et `/api/can/diagnostics` → tableau trié par horodatage et compteurs par message.

#### Diagnostics
- Se connecte à `/api/ws/live`, lit `/api/status` au chargement et surveille les alertes collision, l'état AEB et l'état de lecture de la vidéo.

#### Source vidéo supprimée
- `/api/vision/timeline` renvoie `404` avec `status: "unavailable"` et `source_unavailable.filename`.
- Le panneau affiche « Source vidéo indisponible », arrête le polling et propose de sélectionner ou d'importer une autre vidéo.
- Un import effectué depuis le bandeau global relance automatiquement la vérification du panneau.

#### Test & Validation
- Vérifie en lecture seule les endpoints backend : `/api/health`, `/api/status`, `/api/telemetry`, `/api/can/frames`, `/api/health/detailed`.
- Aucun test ne démarre ni n'arrête le moteur : la vidéo dashcam reste l'unique source de l'interface.

### Conception d'interface

- **Thème sombre** (palette grise/noir avec accent bleu/vert).
- **Sidebar** : navigation fixe avec icônes.
- **TopBar** : titre de la page, indicateur de connexion WebSocket, date/heure.
- **Métriques** : cartes avec valeurs, unités, état (neutre/warning/error/success).
- **Tableaux** : trames CAN avec pagination, tri.
- **Graphiques** : Recharts pour la vitesse vs temps, accélération, distance obstacle.
- **Responsive** : s'adapte aux mobiles.

### Bonnes pratiques de sécurité

- **CORS** : Le backend limite les origines aux serveurs Vite locaux (`http://localhost:5173`, `http://127.0.0.1:5173`), surchargeables via `VAEC_CORS_ORIGINS`.
- **Proxy Vite** : Toutes les requêtes `/api` vont vers `http://localhost:8000`.
- **WebSocket** : WebSocket natif vers le chemin relatif `/api/ws/live`, proxifié par Vite vers `ws://localhost:8000`.
- **Sanitisation des erreurs** : Affichage des messages d'erreur, pas de stack trace exposés.

### Tests

- `npm test` : suite Vitest + React Testing Library.
- `npx tsc --noEmit` : vérification TypeScript.

### Licence

MIT — voir le fichier [LICENSE](../LICENSE) à la racine du projet.
