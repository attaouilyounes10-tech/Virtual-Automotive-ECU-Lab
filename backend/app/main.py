"""Main FastAPI application entry point."""

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api import dependencies
from backend.app.routers import simulation, health, websocket, ecu, media, vision


DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]


def allowed_cors_origins() -> list[str]:
    """Origines autorisées par CORS.

    Surchargeable via la variable d'environnement VAEC_CORS_ORIGINS (liste
    séparée par des virgules). En développement, seule l'origine du serveur
    Vite est autorisée : un joker combiné à `allow_credentials` est à la fois
    invalide pour les navigateurs et inutilement permissif.
    """
    raw = os.getenv("VAEC_CORS_ORIGINS", "")
    origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
    return origins or DEFAULT_CORS_ORIGINS

app = FastAPI(
    title="Virtual Automotive CAN Simulation API",
    version="1.0.0",
    description="API for controlling and monitoring the Virtual Automotive CAN Simulation Engine",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
)

# Add CORS middleware to allow frontend development
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include API routers
app.include_router(health.router, prefix="/api", tags=["health"])
app.include_router(simulation.router, prefix="/api", tags=["simulation"])
app.include_router(websocket.router, prefix="/api", tags=["websocket"])
app.include_router(ecu.router, prefix="/api", tags=["ecus"])
app.include_router(media.router, prefix="/api", tags=["media"])
app.include_router(vision.router, prefix="/api", tags=["vision"])


@app.get("/", include_in_schema=False)
async def root():
    return JSONResponse(content={"message": "Virtual Automotive CAN Simulation API"})