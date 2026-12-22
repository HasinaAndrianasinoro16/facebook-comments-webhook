from config import DB_HOST, DB_PORT, DB_SERVICE_NAME, DB_USERNAME
from db.db import _build_dsn, check_connection

print(f"Hôte     : {DB_HOST}")
print(f"Port     : {DB_PORT}")
print(f"Service  : {DB_SERVICE_NAME}")
print(f"User     : {DB_USERNAME}")
print(f"DSN      : {_build_dsn()}")
print()

check_connection()