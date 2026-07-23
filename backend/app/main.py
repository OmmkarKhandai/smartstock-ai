"""FastAPI application entrypoint.

Creates the app and wires up feature routers. Kept deliberately thin —
each feature owns its own router under app/features/<feature>/.
"""

from fastapi import FastAPI

from app.features.health.router import router as health_router

app = FastAPI(title="SmartStock AI", version="0.1.0")
app.include_router(health_router)
