from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    project_name: str = "תזרים — מעקב השקעות"
    environment: str = "development"
    log_level: str = "INFO"

    postgres_db: str = "lotto_intelligence"
    postgres_user: str = "lotto_user"
    postgres_password: str = "lotto_password"
    postgres_host: str = "db"
    postgres_port: int = 5432

    jwt_secret: str = "tazrim-dev-secret-change-me-32chars!"
    # Accounts allowed to hold manager access (every investor's data). Comma list.
    # Any other account with a manager role/flag gets no manager rights at all.
    manager_usernames: str = "admin"
    # Unrelated legacy routers (lotto stats / goturs) stay off in production.
    legacy_routes_enabled: bool = False
    # Brute-force protection for the login form.
    login_max_failures: int = 5
    login_lock_minutes: int = 15
    # Extra origins allowed to call the API from a browser (comma list). The app
    # itself is same-origin and needs none.
    cors_allow_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    jwt_expire_hours: int = 72
    admin_only_maintenance: bool = False
    maintenance_admin_username: str = "admin"
    payment_timing_repair_plan_ids: str = ""
    investor_tutorials_enabled: bool = False
    investor_tutorials_media_dir: str = "/app/tutorial-media"
    app_public_url: str = "http://localhost:5173"
    reset_token_hours: int = 48

    web_push_enabled: bool = False
    web_push_require_notifications: bool = False
    # When true, investors may skip the notifications screen at login and the
    # server does not block them; the screen becomes a recommendation.
    web_push_allow_skip: bool = True
    web_push_vapid_public_key: str = ""
    web_push_vapid_private_key: str = ""
    web_push_vapid_subject: str = ""
    web_push_agreement_reminders_enabled: bool = True
    web_push_agreement_reminder_hour: int = Field(default=10, ge=9, le=19)

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_use_tls: bool = True

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )


settings = Settings()

