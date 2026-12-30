from shop_common.config import MessagingSettings, PostgresSettings


class Settings(PostgresSettings, MessagingSettings):
    catalog_url: str
