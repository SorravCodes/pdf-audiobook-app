from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from backend.auth_router import router as auth_router
from backend.books_router import router as books_router
from backend.config import settings
from backend.database import Base, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

origins = [origin.strip() for origin in settings.allowed_origins.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(books_router)


@app.get("/", tags=["System"])
def read_root():
    return {
        "message": "PDF to Audiobook API is running",
        "supported_languages": ["en", "hi"],
        "version": settings.app_version,
    }


@app.get("/health", tags=["System"])
def health_check():
    return {"status": "healthy", "environment": settings.environment}