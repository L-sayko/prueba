"""
db_connection.py
================
Capa de conexion a base de datos con soporte para SQLite y PostgreSQL.

La app usa SQLite por defecto, pero puede apuntar a PostgreSQL con variables
de entorno sin cambiar la logica de negocio.
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
from pathlib import Path
from typing import Any


logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "control_asistencia.db"
SQLITE_SCHEMA_PATH = BASE_DIR / "schema.sql"
POSTGRES_SCHEMA_PATH = BASE_DIR / "schema.postgresql.sql"
DB_ENV_PATH = BASE_DIR / "db_island.env"

SEED_USUARIOS = [
    ("admin", "admin123", "Administrador del sistema", "ADMIN"),
    ("profesor", "profesor123", "Profesor / Coordinador", "PROFESOR"),
]

SEED_SECCIONES = [
    ("DS1A", "Desarrollo de Software 1A"),
    ("DS2A", "Desarrollo de Software 2A"),
    ("DS3A", "Desarrollo de Software 3A"),
]

SEED_ESTUDIANTES = [
    ("6052414", "Ana Maria", "Garcia Lopez", "DS1A"),
    ("6052415", "Carlos", "Martinez Ruiz", "DS1A"),
    ("6052416", "Sofia", "Hernandez Paz", "DS1A"),
    ("6053414", "Diego", "Lopez Morales", "DS2A"),
    ("6053415", "Valentina", "Rodriguez Cruz", "DS2A"),
    ("6053416", "Andres", "Perez Fuentes", "DS2A"),
    ("6054414", "Isabella", "Ramirez Vega", "DS3A"),
    ("6054415", "Sebastian", "Torres Castillo", "DS3A"),
    ("6054416", "Lucia", "Flores Mendoza", "DS3A"),
]


def _cargar_env_simple(ruta: Path) -> dict[str, str]:
    """Carga archivos .env simples sin depender de python-dotenv."""
    datos: dict[str, str] = {}
    if not ruta.exists():
        return datos

    for linea in ruta.read_text(encoding="utf-8").splitlines():
        limpia = linea.strip()
        if not limpia or limpia.startswith("#") or "=" not in limpia:
            continue
        clave, valor = limpia.split("=", 1)
        datos[clave.strip()] = valor.strip().strip('"').strip("'")
    return datos


def cargar_schema_sql(engine: str) -> str:
    """Carga el esquema correcto para el motor seleccionado."""
    ruta = POSTGRES_SCHEMA_PATH if engine == "postgres" else SQLITE_SCHEMA_PATH
    if ruta.exists():
        return ruta.read_text(encoding="utf-8")
    raise FileNotFoundError(f"No se encontro el esquema esperado: {ruta}")


class DatabaseManager:
    """Gestiona la conexion y expone consultas como diccionarios."""

    def __init__(self, config: dict | None = None):
        env_file = _cargar_env_simple(DB_ENV_PATH)
        self._config = {**env_file, **os.environ, **(config or {})}
        self.engine = self._config.get("DB_ENGINE", self._config.get("engine", "sqlite")).lower()
        self._database_url = self._config.get("DATABASE_URL", self._config.get("database_url", "")).strip()
        self._db_path = Path(self._config.get("DB_PATH", self._config.get("database", DEFAULT_DB_PATH))).expanduser()
        self._connection: Any | None = None
        self.conectar()

    # ------------------------------------------------------------------
    # Conexion y esquema
    # ------------------------------------------------------------------
    def conectar(self) -> bool:
        """Abre la conexion y aplica el esquema si hace falta."""
        try:
            if self._connection is not None:
                try:
                    self._ping()
                    return True
                except Exception:
                    self._connection = None

            if self.engine == "postgres":
                self._connection = self._conectar_postgres()
            else:
                self._connection = self._conectar_sqlite()

            self._aplicar_esquema_y_semillas()
            logger.info("Conexion %s establecida.", self.engine.upper())
            return True
        except Exception as exc:
            logger.error("Error al conectar con la base de datos: %s", exc)
            self._connection = None
            return False

    def _conectar_sqlite(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conexion = sqlite3.connect(self._db_path)
        conexion.row_factory = sqlite3.Row
        conexion.execute("PRAGMA foreign_keys = ON;")
        return conexion

    def _conectar_postgres(self):
        if self._database_url:
            try:
                import psycopg
                from psycopg.rows import dict_row

                return psycopg.connect(self._database_url, row_factory=dict_row)
            except ImportError:
                import psycopg2
                from psycopg2.extras import RealDictCursor

                return psycopg2.connect(self._database_url, cursor_factory=RealDictCursor)

        host = self._config.get("DB_HOST", self._config.get("host", "localhost"))
        port = int(self._config.get("DB_PORT", self._config.get("port", 5432)))
        dbname = self._config.get("DB_NAME", self._config.get("dbname", "island"))
        user = self._config.get("DB_USER", self._config.get("user", "postgres"))
        password = self._config.get("DB_PASSWORD", self._config.get("password", ""))
        sslmode = self._config.get("DB_SSLMODE", self._config.get("sslmode", "prefer"))

        try:
            import psycopg
            from psycopg.rows import dict_row

            return psycopg.connect(
                host=host,
                port=port,
                dbname=dbname,
                user=user,
                password=password,
                sslmode=sslmode,
                row_factory=dict_row,
            )
        except ImportError:
            import psycopg2
            from psycopg2.extras import RealDictCursor

            return psycopg2.connect(
                host=host,
                port=port,
                dbname=dbname,
                user=user,
                password=password,
                sslmode=sslmode,
                cursor_factory=RealDictCursor,
            )

    def _aplicar_esquema_y_semillas(self) -> None:
        schema_sql = cargar_schema_sql(self.engine)
        if self.engine == "postgres":
            self._ejecutar_script_postgres(schema_sql)
        else:
            assert isinstance(self._connection, sqlite3.Connection)
            self._connection.executescript(schema_sql)

        self._sembrar_datos()

    def _sembrar_datos(self) -> None:
        if self.engine == "postgres":
            self._ejecutar_postgres(
                """
                INSERT INTO usuarios (usuario, password, nombre_completo, rol)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (usuario) DO NOTHING
                """,
                SEED_USUARIOS,
                many=True,
            )
            self._ejecutar_postgres(
                """
                INSERT INTO secciones (codigo_seccion, nombre)
                VALUES (%s, %s)
                ON CONFLICT (codigo_seccion) DO NOTHING
                """,
                SEED_SECCIONES,
                many=True,
            )
            total = self.obtener_uno("SELECT COUNT(*) AS total FROM estudiantes") or {}
            if int(total.get("total") or 0) == 0:
                self._ejecutar_postgres(
                    """
                    INSERT INTO estudiantes (id_estudiante, nombre, apellido, codigo_seccion)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (id_estudiante) DO NOTHING
                    """,
                    SEED_ESTUDIANTES,
                    many=True,
                )
            return

        assert isinstance(self._connection, sqlite3.Connection)
        cursor = self._connection.cursor()
        try:
            cursor.executemany(
                """
                INSERT OR IGNORE INTO usuarios (usuario, password, nombre_completo, rol)
                VALUES (?, ?, ?, ?)
                """,
                SEED_USUARIOS,
            )
            cursor.executemany(
                """
                INSERT OR IGNORE INTO secciones (codigo_seccion, nombre)
                VALUES (?, ?)
                """,
                SEED_SECCIONES,
            )
            cursor.execute("SELECT COUNT(*) AS total FROM estudiantes")
            total = cursor.fetchone()["total"]
            if int(total or 0) == 0:
                cursor.executemany(
                    """
                    INSERT INTO estudiantes (id_estudiante, nombre, apellido, codigo_seccion)
                    VALUES (?, ?, ?, ?)
                    """,
                    SEED_ESTUDIANTES,
                )
            self._connection.commit()
        finally:
            cursor.close()

    # ------------------------------------------------------------------
    # Helpers de bajo nivel
    # ------------------------------------------------------------------
    def _translate_query(self, query: str) -> str:
        if self.engine != "postgres":
            return query
        return query.replace("?", "%s")

    def _ejecutar_postgres(self, query: str, params: Any = None, many: bool = False) -> None:
        consulta = self._translate_query(query)
        cursor = self._connection.cursor()
        try:
            if many:
                cursor.executemany(consulta, params or [])
            else:
                cursor.execute(consulta, params or ())
            self._connection.commit()
        finally:
            cursor.close()

    def _ejecutar_script_postgres(self, script: str) -> None:
        bloques = []
        acumulado = []
        for linea in script.splitlines():
            limpia = linea.strip()
            if not limpia or limpia.startswith("--"):
                continue
            acumulado.append(linea)
        script_limpio = "\n".join(acumulado)
        for sentencia in script_limpio.split(";"):
            limpia = sentencia.strip()
            if limpia:
                bloques.append(limpia)

        cursor = self._connection.cursor()
        try:
            for sentencia in bloques:
                cursor.execute(sentencia)
            self._connection.commit()
        finally:
            cursor.close()

    def _filas_a_diccionarios(self, cursor) -> list[dict]:
        columnas = [col[0] for col in cursor.description] if cursor.description else []
        filas = cursor.fetchall()
        resultado: list[dict] = []
        for fila in filas:
            if isinstance(fila, dict):
                resultado.append(dict(fila))
            elif hasattr(fila, "keys"):
                resultado.append(dict(fila))
            else:
                resultado.append({columna: fila[idx] for idx, columna in enumerate(columnas)})
        return resultado

    def _fila_a_diccionario(self, cursor) -> dict | None:
        columnas = [col[0] for col in cursor.description] if cursor.description else []
        fila = cursor.fetchone()
        if fila is None:
            return None
        if isinstance(fila, dict):
            return dict(fila)
        if hasattr(fila, "keys"):
            return dict(fila)
        return {columna: fila[idx] for idx, columna in enumerate(columnas)}

    def _ping(self) -> None:
        cursor = self._connection.cursor()
        try:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        finally:
            cursor.close()

    # ------------------------------------------------------------------
    # API publica
    # ------------------------------------------------------------------
    def ejecutar_query(self, query: str, params: tuple | list | None = None) -> bool:
        if not self._verificar_conexion():
            logger.error("No hay conexion disponible para ejecutar la consulta.")
            return False

        consulta = self._translate_query(query)
        try:
            cursor = self._connection.cursor()
            cursor.execute(consulta, params or ())
            self._connection.commit()
            cursor.close()
            return True
        except Exception as exc:
            logger.error("Error al ejecutar query: %s\nQuery: %s\nParams: %s", exc, query, params)
            return False

    def obtener_uno(self, query: str, params: tuple | list | None = None) -> dict | None:
        if not self._verificar_conexion():
            return None

        consulta = self._translate_query(query)
        try:
            cursor = self._connection.cursor()
            cursor.execute(consulta, params or ())
            fila = self._fila_a_diccionario(cursor)
            cursor.close()
            return fila
        except Exception as exc:
            logger.error("Error en obtener_uno: %s", exc)
            return None

    def obtener_todos(self, query: str, params: tuple | list | None = None) -> list[dict]:
        if not self._verificar_conexion():
            return []

        consulta = self._translate_query(query)
        try:
            cursor = self._connection.cursor()
            cursor.execute(consulta, params or ())
            filas = self._filas_a_diccionarios(cursor)
            cursor.close()
            return filas
        except Exception as exc:
            logger.error("Error en obtener_todos: %s", exc)
            return []

    def esta_conectado(self) -> bool:
        try:
            self._verificar_conexion()
            return self._connection is not None
        except Exception:
            return False

    def cerrar(self) -> None:
        try:
            if self._connection is not None:
                self._connection.close()
                self._connection = None
                logger.info("Conexion cerrada.")
        except Exception as exc:
            logger.error("Error al cerrar conexion: %s", exc)

    def _verificar_conexion(self) -> bool:
        try:
            if self._connection is None:
                return self.conectar()
            self._ping()
            return True
        except Exception:
            self._connection = None
            return self.conectar()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.cerrar()
