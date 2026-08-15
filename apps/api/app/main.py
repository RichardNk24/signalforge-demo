from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router
from app.core.config import get_settings
from app.db.postgres import init_postgres

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_postgres()
    yield


app = FastAPI(
    title="SignalForge API",
    version="0.3.3.1",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router)
