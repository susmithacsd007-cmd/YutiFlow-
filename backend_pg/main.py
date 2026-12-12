from contextlib import asynccontextmanager
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend_pg.api.status import router
from backend_pg.api import agent_tools, assistant, workspace_setup, inventory_intake, order_intake, order_actuals
from backend_pg.api import workflow
from backend_pg.api import initial_pay, inventory, manufacturing, member_work, onboarding, orders, payouts, planned_orders, production, prototype, recovery, workforce
from backend_pg.core.config import Settings
from backend_pg.core.http import register_error_handlers, request_id_middleware
from backend_pg.core.security import AttemptLimits, Sessions
from backend_pg.db.session import build_sessions
from backend_pg.services.auth import CoordinatorAuth


def create_app():
    settings = Settings.load()
    url = os.getenv("DATABASE_URL")
    engine, sessions = build_sessions(url) if url else (None, None)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            if engine:
                engine.dispose()

    app = FastAPI(title="YuktiFlow PostgreSQL foundation", lifespan=lifespan)
    app.state.sessions = sessions
    app.state.tool_sessions = Sessions(lifetime=agent_tools.TOOL_TTL, capacity=128)
    app.state.registration_limits = AttemptLimits(per_address=12, per_account=4, window=600)
    app.state.inventory_preview_limits = AttemptLimits(per_address=40, per_account=20, window=60)
    app.state.order_intake_limits = AttemptLimits(per_address=25, per_account=10, window=60)
    app.state.assistant_limits = AttemptLimits(per_address=40, per_account=15, window=60)
    app.state.auth = CoordinatorAuth(lambda email: prototype.lookup(sessions, email),
                                     Sessions(lifetime=settings.session_ttl_seconds), AttemptLimits()) if sessions else None
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                       allow_methods=["GET", "POST", "PUT"], allow_headers=["X-Request-ID", "Authorization", "Content-Type", "Idempotency-Key"],
                       expose_headers=["X-Request-ID"])
    app.middleware("http")(request_id_middleware)
    register_error_handlers(app)
    app.include_router(router)
    app.include_router(router, prefix="/api/v1", include_in_schema=False)
    app.include_router(prototype.router, prefix="/api/v1")
    app.include_router(orders.router, prefix="/api/v1")
    app.include_router(onboarding.router, prefix="/api/v1")
    app.include_router(workspace_setup.router, prefix="/api/v1")
    app.include_router(workforce.router, prefix="/api/v1")
    app.include_router(manufacturing.router, prefix="/api/v1")
    app.include_router(inventory.router, prefix="/api/v1")
    app.include_router(inventory_intake.router, prefix="/api/v1")
    app.include_router(planned_orders.router, prefix="/api/v1")
    app.include_router(order_intake.router, prefix="/api/v1")
    app.include_router(order_actuals.router, prefix="/api/v1")
    app.include_router(member_work.router, prefix="/api/v1")
    app.include_router(initial_pay.router, prefix="/api/v1")
    app.include_router(production.router, prefix="/api/v1")
    app.include_router(payouts.router, prefix="/api/v1")
    app.include_router(workflow.router, prefix="/api/v1")
    app.include_router(recovery.router, prefix="/api/v1")
    app.include_router(assistant.router, prefix="/api/v1")
    app.include_router(agent_tools.access, prefix="/api/v1")
    app.include_router(agent_tools.tools, prefix="/api/v1/agent-tools")
    return app


app = create_app()

