import os

# PyMySQL (pur Python, aucune bibliothèque système) tient lieu de MySQLdb quand la base MySQL/MariaDB est demandée.
if os.environ.get("DJANGO_DB_ENGINE") == "mysql":
    import pymysql

    pymysql.install_as_MySQLdb()
