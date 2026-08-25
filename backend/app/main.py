"""FastAPI application entrypoint.

Creates the app and wires up feature routers. Kept deliberately thin —
each feature owns its own router under app/features/<feature>/.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware

from app.features.alerts.router import router as alerts_router
from app.features.auth.router import router as auth_router
from app.features.health.router import router as health_router
from app.features.inventory.router import router as inventory_router
from app.features.inventory.estimate_router import router as stock_estimates_router
from app.features.inventory.stock_check_router import router as stock_checks_router
from app.features.inventory.takings_router import router as takings_router
from app.features.inventory.stock_movement_router import (
    router as stock_movements_router,
)
from app.features.machines.position_router import router as positions_router
from app.features.machines.router import router as machines_router
from app.features.products.batch_router import router as batches_router
from app.features.procurement.router import router as procurement_router
from app.features.products.router import router as products_router
from app.features.sensors.router import router as sensors_router
from app.features.sites.router import router as sites_router
from app.features.tenants.router import router as tenants_router
from app.features.users.router import router as users_router

configure_logging(settings.log_level)

app = FastAPI(title="SmartStock AI", version="0.1.0")

# Added first so it is the outermost middleware: it must see the request
# before anything else can reject it, and the response after everything
# else has shaped it. A CORS rejection is still a request worth counting.
app.add_middleware(RequestContextMiddleware)

# Named origins only, never "*". The API authenticates with a bearer
# token, so a wildcard would let any page a logged-in user happens to
# visit call this API on their behalf.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(tenants_router)
app.include_router(sites_router)
app.include_router(machines_router)
app.include_router(positions_router)
app.include_router(products_router)
app.include_router(batches_router)
app.include_router(inventory_router)
app.include_router(stock_movements_router)
app.include_router(stock_checks_router)
app.include_router(stock_estimates_router)
app.include_router(takings_router)
app.include_router(sensors_router)
app.include_router(alerts_router)
app.include_router(procurement_router)
