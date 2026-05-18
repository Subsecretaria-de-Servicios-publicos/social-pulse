from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "social_pulse_ai"
    ADMIN_TITLE: str = "Social Pulse AI"
    SECRET_KEY: str = "change-me"

    DATABASE_URL: str = (
        "postgresql+psycopg://social_pulse_user:social_pulse_pass"
        "@127.0.0.1:5435/social_pulse_db"
    )

    OPENAI_API_KEY: str = ""
    AI_MODEL: str = "gpt-4o-mini"

    META_ACCESS_TOKEN: str = ""
    META_API_VERSION: str = "v25.0"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Compatibilidad con código existente que usa nombres en minúscula
    @property
    def app_name(self) -> str:
        return self.APP_NAME

    @property
    def admin_title(self) -> str:
        return self.ADMIN_TITLE

    @property
    def secret_key(self) -> str:
        return self.SECRET_KEY

    @property
    def database_url(self) -> str:
        return self.DATABASE_URL

    @property
    def openai_api_key(self) -> str:
        return self.OPENAI_API_KEY

    @property
    def ai_model(self) -> str:
        return self.AI_MODEL

    @property
    def meta_access_token(self) -> str:
        return self.META_ACCESS_TOKEN

    @property
    def meta_api_version(self) -> str:
        return self.META_API_VERSION


settings = Settings()