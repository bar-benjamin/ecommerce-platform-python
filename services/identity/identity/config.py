from pathlib import Path

from pydantic import EmailStr, SecretStr

from shop_common.config import PostgresSettings


class Settings(PostgresSettings):
    jwt_private_key_path: Path
    access_token_minutes: int = 15
    refresh_token_days: int = 14
    first_admin_email: EmailStr | None = None
    first_admin_password: SecretStr | None = None
