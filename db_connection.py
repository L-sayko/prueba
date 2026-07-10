"""
db_connection.py
================
Modulo de conexion a SQLite.
Gestiona la conexion local, creacion automatica de tablas y cierre seguro.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler("app.log", encoding="utf-8"), logging.StreamHandler()],
)
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "control_asistencia.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"
SCHEMA_LEGACY_PATH = BASE_DIR / "schema.sqlite"


DEFAULT_SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS secciones (
    codigo_seccion  TEXT PRIMARY KEY,
    nombre          TEXT NOT NULL,
    activo          INTEGER NOT NULL DEFAULT 1,
    fecha_registro  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS estudiantes (
    id_estudiante   TEXT PRIMARY KEY,
    nombre          TEXT NOT NULL,
    apellido        TEXT NOT NULL,
    codigo_seccion  TEXT NOT NULL,
    correo_encargado TEXT NOT NULL DEFAULT '',
    activo          INTEGER NOT NULL DEFAULT 1,
    fecha_registro  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE INDEX IF NOT EXISTS idx_estudiantes_seccion ON estudiantes(codigo_seccion);
CREATE INDEX IF NOT EXISTS idx_estudiantes_nombre ON estudiantes(apellido, nombre);

CREATE TABLE IF NOT EXISTS asistencia (
    id_asistencia   INTEGER PRIMARY KEY AUTOINCREMENT,
    id_estudiante   TEXT NOT NULL,
    fecha           TEXT NOT NULL,
    hora            TEXT NOT NULL,
    tipo_evento     TEXT NOT NULL CHECK (tipo_evento IN ('INGRESO', 'SALIDA')),
    turno           TEXT NOT NULL DEFAULT 'MATUTINO',
    estado_alerta   TEXT NOT NULL DEFAULT 'NORMAL',
    detalle_alerta  TEXT NOT NULL DEFAULT 'Dentro del horario',
    FOREIGN KEY (id_estudiante) REFERENCES estudiantes(id_estudiante)
        ON UPDATE CASCADE
        ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_asistencia_fecha ON asistencia(fecha);
CREATE INDEX IF NOT EXISTS idx_asistencia_estudiante_fecha ON asistencia(id_estudiante, fecha);
CREATE INDEX IF NOT EXISTS idx_asistencia_fecha_hora ON asistencia(fecha, hora, id_asistencia);

DROP VIEW IF EXISTS v_registros_estudiantes;
DROP VIEW IF EXISTS v_reporte_movimientos;
DROP VIEW IF EXISTS v_ultimos_movimientos;

CREATE VIEW IF NOT EXISTS v_registros_estudiantes AS
    SELECT
        e.id_estudiante,
        e.nombre,
        e.apellido,
        e.nombre || ' ' || e.apellido AS nombre_completo,
        e.codigo_seccion,
        e.correo_encargado,
        COALESCE(s.nombre, e.codigo_seccion) AS seccion,
        e.activo,
        e.fecha_registro
    FROM estudiantes e
    LEFT JOIN secciones s ON s.codigo_seccion = e.codigo_seccion
    ORDER BY e.codigo_seccion, e.apellido, e.nombre;

CREATE VIEW IF NOT EXISTS v_reporte_movimientos AS
    SELECT
        a.id_asistencia,
        a.id_estudiante,
        e.nombre || ' ' || e.apellido AS nombre_completo,
        e.codigo_seccion,
        a.fecha,
        a.hora,
        a.tipo_evento,
        a.turno,
                a.estado_alerta,
                a.detalle_alerta,
                CASE
                    WHEN a.tipo_evento = 'INGRESO' THEN 'ENTRO'
                    ELSE 'SALIO'
        END AS movimiento
    FROM asistencia a
    INNER JOIN estudiantes e ON a.id_estudiante = e.id_estudiante
    ORDER BY a.fecha DESC, a.hora DESC, a.id_asistencia DESC;

CREATE VIEW IF NOT EXISTS v_ultimos_movimientos AS
    SELECT
        a.id_asistencia,
        a.id_estudiante,
        e.nombre || ' ' || e.apellido AS nombre_completo,
        e.codigo_seccion,
        a.fecha,
        a.hora,
        a.tipo_evento,
        a.turno,
        a.estado_alerta,
        a.detalle_alerta
    FROM asistencia a
    INNER JOIN estudiantes e ON a.id_estudiante = e.id_estudiante
    ORDER BY a.fecha DESC, a.hora DESC, a.id_asistencia DESC;
"""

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


def cargar_schema_sql() -> str:
    """Carga el esquema externo si existe; usa el esquema interno como respaldo."""
    for ruta in (SCHEMA_PATH, SCHEMA_LEGACY_PATH):
        if ruta.exists():
            return ruta.read_text(encoding="utf-8")
    return DEFAULT_SCHEMA_SQL


class DatabaseManager:
    """Gestiona la conexion a SQLite y normaliza el acceso a filas dict."""

    def __init__(self, config: dict | None = None):
        self._config = config or {}
        self._db_path = Path(self._config.get("database", DEFAULT_DB_PATH)).expanduser()
        self._connection: sqlite3.Connection | None = None
        self.conectar()

    def conectar(self) -> bool:
        """Abre la conexion SQLite y crea el esquema si hace falta."""
        try:
            if self._connection is not None:
                try:
                    self._connection.execute("SELECT 1")
                    return True
                except sqlite3.Error:
                    self._connection = None

            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._connection = sqlite3.connect(self._db_path)
            self._connection.row_factory = sqlite3.Row
            self._connection.execute("PRAGMA foreign_keys = ON;")
            schema_sql = cargar_schema_sql()
            self._connection.executescript(self._solo_tablas_e_indices(schema_sql))
            self._migrar_estudiantes()
            self._migrar_asistencia()
            self._connection.executescript(schema_sql)
            self._sembrar_datos()
            logger.info("Conexion SQLite establecida en %s", self._db_path)
            return True
        except sqlite3.Error as exc:
            logger.error("Error al conectar con SQLite: %s", exc)
            self._connection = None
            return False

    def _sembrar_datos(self):
        cursor = self._connection.cursor()
        try:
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

    def _migrar_asistencia(self):
        columnas = {
            fila["name"]
            for fila in self._connection.execute("PRAGMA table_info(asistencia)").fetchall()
        }
        nuevas_columnas = {
            "turno": "ALTER TABLE asistencia ADD COLUMN turno TEXT NOT NULL DEFAULT 'MATUTINO'",
            "estado_alerta": "ALTER TABLE asistencia ADD COLUMN estado_alerta TEXT NOT NULL DEFAULT 'NORMAL'",
            "detalle_alerta": "ALTER TABLE asistencia ADD COLUMN detalle_alerta TEXT NOT NULL DEFAULT 'Dentro del horario'",
        }

        for columna, sql in nuevas_columnas.items():
            if columna not in columnas:
                self._connection.execute(sql)

        self._recalcular_alertas_existentes()
        self._connection.commit()

    def _recalcular_alertas_existentes(self):
        self._connection.execute(
            """
            UPDATE asistencia
            SET
                turno = CASE
                    WHEN time(hora) < '12:30:00' THEN 'MATUTINO'
                    ELSE 'VESPERTINO'
                END,
                estado_alerta = CASE
                    WHEN tipo_evento = 'INGRESO'
                         AND time(hora) < '12:30:00'
                         AND time(hora) < '07:00:00'
                        THEN 'ENTRADA TEMPRANA'
                    WHEN tipo_evento = 'INGRESO'
                         AND time(hora) < '12:30:00'
                         AND time(hora) > '07:00:00'
                        THEN 'ENTRADA TARDIA'
                    WHEN tipo_evento = 'INGRESO'
                         AND time(hora) >= '12:30:00'
                         AND time(hora) < '13:00:00'
                        THEN 'ENTRADA TEMPRANA'
                    WHEN tipo_evento = 'INGRESO'
                         AND time(hora) >= '12:30:00'
                         AND time(hora) > '13:00:00'
                        THEN 'ENTRADA TARDIA'
                    WHEN tipo_evento = 'SALIDA'
                         AND time(hora) < '12:30:00'
                         AND time(hora) < '11:45:00'
                        THEN 'SALIDA TEMPRANA'
                    WHEN tipo_evento = 'SALIDA'
                         AND time(hora) < '12:30:00'
                         AND time(hora) > '11:45:00'
                        THEN 'SALIDA TARDIA'
                    WHEN tipo_evento = 'SALIDA'
                         AND time(hora) >= '12:30:00'
                         AND time(hora) < '17:45:00'
                        THEN 'SALIDA TEMPRANA'
                    WHEN tipo_evento = 'SALIDA'
                         AND time(hora) >= '12:30:00'
                         AND time(hora) > '17:45:00'
                        THEN 'SALIDA TARDIA'
                    ELSE 'NORMAL'
                END,
                detalle_alerta = CASE
                    WHEN tipo_evento = 'INGRESO'
                         AND time(hora) < '12:30:00'
                         AND time(hora) < '07:00:00'
                        THEN 'Entrada antes de las 07:00'
                    WHEN tipo_evento = 'INGRESO'
                         AND time(hora) < '12:30:00'
                         AND time(hora) > '07:00:00'
                        THEN 'Entrada despues de las 07:00'
                    WHEN tipo_evento = 'INGRESO'
                         AND time(hora) >= '12:30:00'
                         AND time(hora) < '13:00:00'
                        THEN 'Entrada antes de las 13:00'
                    WHEN tipo_evento = 'INGRESO'
                         AND time(hora) >= '12:30:00'
                         AND time(hora) > '13:00:00'
                        THEN 'Entrada despues de las 13:00'
                    WHEN tipo_evento = 'SALIDA'
                         AND time(hora) < '12:30:00'
                         AND time(hora) < '11:45:00'
                        THEN 'Salida antes de las 11:45'
                    WHEN tipo_evento = 'SALIDA'
                         AND time(hora) < '12:30:00'
                         AND time(hora) > '11:45:00'
                        THEN 'Salida despues de las 11:45'
                    WHEN tipo_evento = 'SALIDA'
                         AND time(hora) >= '12:30:00'
                         AND time(hora) < '17:45:00'
                        THEN 'Salida antes de las 17:45'
                    WHEN tipo_evento = 'SALIDA'
                         AND time(hora) >= '12:30:00'
                         AND time(hora) > '17:45:00'
                        THEN 'Salida despues de las 17:45'
                    ELSE 'Dentro del horario'
                END
            """
        )

    def _migrar_estudiantes(self):
        columnas = {
            fila["name"]
            for fila in self._connection.execute("PRAGMA table_info(estudiantes)").fetchall()
        }
        if "correo_encargado" not in columnas:
            self._connection.execute(
                "ALTER TABLE estudiantes ADD COLUMN correo_encargado TEXT NOT NULL DEFAULT ''"
            )

    @staticmethod
    def _solo_tablas_e_indices(schema_sql: str) -> str:
        lineas_sin_comentarios = [
            linea for linea in schema_sql.splitlines() if not linea.strip().startswith("--")
        ]
        schema_limpio = "\n".join(lineas_sin_comentarios)
        partes = []
        for sentencia in schema_limpio.split(";"):
            limpia = sentencia.strip()
            mayuscula = limpia.upper()
            if (
                mayuscula.startswith("PRAGMA")
                or mayuscula.startswith("CREATE TABLE")
                or mayuscula.startswith("CREATE INDEX")
            ):
                partes.append(limpia + ";")
        return "\n".join(partes)

    def _verificar_conexion(self) -> bool:
        try:
            return self.conectar()
        except sqlite3.Error:
            return False

    def ejecutar_query(self, query: str, params: tuple | list | None = None) -> bool:
        if not self._verificar_conexion():
            logger.error("No hay conexion disponible para ejecutar la consulta.")
            return False

        try:
            cursor = self._connection.cursor()
            cursor.execute(query, params or ())
            self._connection.commit()
            cursor.close()
            return True
        except sqlite3.Error as exc:
            logger.error("Error al ejecutar query: %s\nQuery: %s\nParams: %s", exc, query, params)
            return False

    def obtener_uno(self, query: str, params: tuple | list | None = None) -> dict | None:
        if not self._verificar_conexion():
            return None

        try:
            cursor = self._connection.cursor()
            cursor.execute(query, params or ())
            fila = cursor.fetchone()
            cursor.close()
            return dict(fila) if fila is not None else None
        except sqlite3.Error as exc:
            logger.error("Error en obtener_uno: %s", exc)
            return None

    def obtener_todos(self, query: str, params: tuple | list | None = None) -> list[dict]:
        if not self._verificar_conexion():
            return []

        try:
            cursor = self._connection.cursor()
            cursor.execute(query, params or ())
            filas = cursor.fetchall()
            cursor.close()
            return [dict(fila) for fila in filas]
        except sqlite3.Error as exc:
            logger.error("Error en obtener_todos: %s", exc)
            return []

    def esta_conectado(self) -> bool:
        try:
            return self._connection is not None
        except sqlite3.Error:
            return False

    def cerrar(self):
        try:
            if self._connection is not None:
                self._connection.close()
                self._connection = None
                logger.info("Conexion SQLite cerrada.")
        except sqlite3.Error as exc:
            logger.error("Error al cerrar conexion: %s", exc)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.cerrar()
