from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/sales_intel"
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    serpapi_key: str = ""

    max_concurrency: int = 3            
    max_pages_per_site: int = 4        
    request_timeout_seconds: float = 15.0
    max_content_chars: int = 12000     
    user_agent: str = (
        "Mozilla/5.0 (compatible; SalesIntelBot/1.0; +https://github.com/)"
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()