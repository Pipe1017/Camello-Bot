from pydantic_settings import BaseSettings
from pydantic import Field
import os


class Settings(BaseSettings):
    # Telegram
    telegram_bot_token: str = Field(..., env="TELEGRAM_BOT_TOKEN")
    telegram_admin_chat_id: int = Field(..., env="TELEGRAM_ADMIN_CHAT_ID")
    
    # Ollama
    ollama_host: str = Field(default="http://localhost:11434", env="OLLAMA_HOST")
    ollama_model: str = Field(default="mistral:7b-instruct-q4_K_M", env="OLLAMA_MODEL")
    
    # Database
    database_url: str = Field(default="sqlite+aiosqlite:///./data/jobs.db", env="DATABASE_URL")
    
    # Search
    default_city: str = Field(default="Medellín", env="DEFAULT_CITY")
    default_min_salary: int = Field(default=6000000, env="DEFAULT_MIN_SALARY")
    search_interval_hours: int = Field(default=2, env="SEARCH_INTERVAL_HOURS")
    max_jobs_per_source: int = Field(default=10, env="MAX_JOBS_PER_SOURCE")
    
    # Notifications
    min_score_to_notify: float = Field(default=6.0, env="MIN_SCORE_TO_NOTIFY")
    
    # Paths
    data_dir: str = Field(default="./data")
    cvs_dir: str = Field(default="./data/cvs")
    
    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
    
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        os.makedirs(self.data_dir, exist_ok=True)
        os.makedirs(self.cvs_dir, exist_ok=True)


settings = Settings()
