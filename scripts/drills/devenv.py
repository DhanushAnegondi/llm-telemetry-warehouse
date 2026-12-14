import os


def env(name: str, default: str) -> str:
    return os.environ.get(name) or default


ADMIN_USER = env("POSTGRES_USER", "ltw_admin")
ADMIN_DSN = env(
    "LTW_TEST_ADMIN_DSN",
    f"postgresql://{ADMIN_USER}:{env('POSTGRES_PASSWORD', 'ltw_dev_admin')}@127.0.0.1:55432/ltw",
)
APP_PASSWORD = env("LTW_APP_PASSWORD", "ltw_dev_app")
RABBIT_USER = env("RABBITMQ_DEFAULT_USER", "ltw")
RABBIT_PASS = env("RABBITMQ_DEFAULT_PASS", "ltw_dev_rabbit")
AMQP = env("LTW_AMQP_URL", f"amqp://{RABBIT_USER}:{RABBIT_PASS}@127.0.0.1:55672/%2F")


def app_dsn(dbname: str) -> str:
    return f"postgresql://ltw_app:{APP_PASSWORD}@127.0.0.1:55432/{dbname}"
