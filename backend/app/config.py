from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    APP_NAME: str = "Personal Knowledge Agent"
    DEBUG: bool = False

    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 3306
    DB_USER: str = "root"
    DB_PASSWORD: str = ""
    DB_NAME: str = "knowledge_agent"

    @property
    def database_url(self) -> URL:
        return URL.create(
            "mysql+aiomysql",
            username=self.DB_USER,
            password=self.DB_PASSWORD,
            host=self.DB_HOST,
            port=self.DB_PORT,
            database=self.DB_NAME,
            query={"charset": "utf8mb4"},
        )

    @property
    def database_url_sync(self) -> URL:
        return URL.create(
            "mysql+pymysql",
            username=self.DB_USER,
            password=self.DB_PASSWORD,
            host=self.DB_HOST,
            port=self.DB_PORT,
            database=self.DB_NAME,
            query={"charset": "utf8mb4"},
        )

    SECRET_KEY: str = Field(
        default="",
        validation_alias=AliasChoices("SECRET_KEY", "JWT_SECRET"),
    )
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default=15,
        validation_alias=AliasChoices(
            "ACCESS_TOKEN_EXPIRE_MINUTES",
            "ACCESS_TOKEN_MINUTES",
        ),
    )
    
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ACCESS_COOKIE_NAME: str = "access_token"
    REFRESH_COOKIE_NAME: str = "refresh_token"
    COOKIE_SECURE: bool = False
    CORS_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = ""
    OPENAI_MODEL: str = ""
    OPENAI_EMBEDDING_BASE_URL: str = ""
    OPENAI_EMBEDDING_API_KEY: str = ""
    OPENAI_EMBEDDING_MODEL: str = "text-embedding-3-small"
    AI_REQUEST_TIMEOUT: float = 120

    @property
    def embedding_base_url(self) -> str:
        return self.OPENAI_EMBEDDING_BASE_URL or self.OPENAI_BASE_URL

    @property
    def embedding_api_key(self) -> str:
        return self.OPENAI_EMBEDDING_API_KEY or self.OPENAI_API_KEY

    UPLOAD_DIR: Path = BACKEND_DIR / "storage" / "uploads"
    MAX_UPLOAD_BYTES: int = 20 * 1024 * 1024
    CHUNK_SIZE: int = 1600
    CHUNK_CONTEXT_CHARS: int = 320
    AI_CHUNK_PLAN_SAMPLE_CHARS: int = 3000
    AI_CHUNK_PLAN_MAX_TOKENS: int = 600
    AGENT_INLINE_SOURCE_CHARS: int = 1500
    AGENT_PLAN_MAX_TOKENS: int = 2000
    AI_REVIEW_CONCURRENCY: int = 3
    AI_REVIEW_MAX_TOKENS: int = 10000


settings = Settings()
