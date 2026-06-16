from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "social_pulse_ai"
    ADMIN_TITLE: str = "Social Pulse AI"
    SECRET_KEY: str = "change-me"

    DATABASE_URL: str = (
        "postgresql+psycopg://social_pulse_user:social_pulse_pass"
        "@127.0.0.1:5435/social_pulse_db"
    )

    # IA configurable
    # Valores válidos: openai | gemini
    AI_PROVIDER: str = "gemini"

    # OpenAI
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o-mini"

    # Gemini
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = "gemini-2.5-flash"

    # Compatibilidad genérica.
    # Si existe, puede ser usado como fallback.
    AI_MODEL: str = ""

    # Meta / Facebook API
    META_ACCESS_TOKEN: str = ""
    META_API_VERSION: str = "v25.0"

    # Usuario administrador inicial. Se crea solo si no existe ningún ADMIN.
    DEFAULT_ADMIN_EMAIL: str = "admin@socialpulse.local"
    DEFAULT_ADMIN_PASSWORD: str = "Admin1234!"
    DEFAULT_ADMIN_NAME: str = "Administrador"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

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
    def ai_provider(self) -> str:
        return self.AI_PROVIDER

    @property
    def openai_api_key(self) -> str:
        return self.OPENAI_API_KEY

    @property
    def openai_model(self) -> str:
        return self.OPENAI_MODEL

    @property
    def gemini_api_key(self) -> str:
        return self.GEMINI_API_KEY

    @property
    def gemini_model(self) -> str:
        return self.GEMINI_MODEL

    @property
    def ai_model(self) -> str:
        return self.AI_MODEL

    @property
    def meta_access_token(self) -> str:
        return self.META_ACCESS_TOKEN

    @property
    def meta_api_version(self) -> str:
        return self.META_API_VERSION

    @property
    def default_admin_email(self) -> str:
        return self.DEFAULT_ADMIN_EMAIL

    @property
    def default_admin_password(self) -> str:
        return self.DEFAULT_ADMIN_PASSWORD

    @property
    def default_admin_name(self) -> str:
        return self.DEFAULT_ADMIN_NAME


settings = Settings()