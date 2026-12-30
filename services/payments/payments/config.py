from shop_common.config import MessagingSettings, PostgresSettings


class Settings(PostgresSettings, MessagingSettings):
    pass
