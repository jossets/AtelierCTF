"""API REST interne de l'agent (docs/specs.md §6.1). Appelée uniquement par le serveur web."""
from __future__ import annotations

import hmac
import logging
import threading
from contextlib import asynccontextmanager
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import AgentSettings, get_settings
from .orchestrator import AgentError, Orchestrator
from .schemas import Extend, InstanceCreate, InstanceInfo, Reconcile, ReconcileResult

log = logging.getLogger("atelier.agent")
_bearer = HTTPBearer(auto_error=False)


def create_app(settings: AgentSettings | None = None, orchestrator: Orchestrator | None = None) -> FastAPI:
    settings = settings or get_settings()
    token = settings.token.get_secret_value().encode()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        orch = orchestrator or Orchestrator(settings)
        app.state.orch = orch
        stop = threading.Event()
        thread = None
        if settings.cleanup_interval > 0:
            def loop() -> None:
                while not stop.is_set():
                    try:
                        orch.cleanup()
                    except Exception:  # noqa: BLE001 - la boucle ne doit jamais mourir
                        log.exception("échec du nettoyage")
                    stop.wait(settings.cleanup_interval)
            thread = threading.Thread(target=loop, name="cleanup", daemon=True)
            thread.start()
        yield
        stop.set()
        if thread:
            thread.join(timeout=5)

    def authenticate(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> None:
        if creds is None or not hmac.compare_digest(creds.credentials.encode(), token):
            raise HTTPException(401, "jeton invalide", headers={"WWW-Authenticate": "Bearer"})

    app = FastAPI(title="AtelierCTF agent", lifespan=lifespan, dependencies=[Depends(authenticate)],
                  docs_url=None, redoc_url=None, openapi_url=None)

    @app.exception_handler(AgentError)
    async def _agent_error(request: Request, exc: AgentError) -> Response:
        return JSONResponse({"detail": exc.message}, status_code=exc.status)

    def orch(request: Request) -> Orchestrator:
        return request.app.state.orch

    # Toutes les routes sont synchrones : FastAPI les exécute dans un pool de threads (le SDK Docker est bloquant).

    @app.post("/instances", status_code=201)
    def create_instance(body: InstanceCreate, o: Orchestrator = Depends(orch)) -> InstanceInfo:
        return o.create(body)

    @app.get("/instances")
    def list_instances(user: int | None = None, o: Orchestrator = Depends(orch)) -> list[InstanceInfo]:
        return o.list(user)

    @app.get("/instances/{instance_id}")
    def get_instance(instance_id: UUID, o: Orchestrator = Depends(orch)) -> InstanceInfo:
        return o.get(str(instance_id))

    @app.post("/instances/{instance_id}/extend")
    def extend_instance(instance_id: UUID, body: Extend, o: Orchestrator = Depends(orch)) -> InstanceInfo:
        return o.extend(str(instance_id), body.ttl)

    @app.delete("/instances/{instance_id}", status_code=204)
    def delete_instance(instance_id: UUID, o: Orchestrator = Depends(orch)) -> Response:
        o.delete(str(instance_id))
        return Response(status_code=204)

    @app.post("/reconcile")
    def reconcile(body: Reconcile, o: Orchestrator = Depends(orch)) -> ReconcileResult:
        return o.reconcile({str(i.id): i.expires_at.timestamp() for i in body.instances})

    @app.post("/cleanup")
    def cleanup(o: Orchestrator = Depends(orch)) -> dict:
        return o.cleanup()

    @app.get("/traefik/config")
    def traefik_config(o: Orchestrator = Depends(orch)) -> dict:
        return o.traefik_config()

    @app.get("/images")
    def images(o: Orchestrator = Depends(orch)) -> list[dict]:
        return o.images()

    @app.get("/health")
    def health(o: Orchestrator = Depends(orch)) -> dict:
        return o.health()

    return app


def app_factory() -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    return create_app()
