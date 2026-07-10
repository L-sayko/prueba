"""
repository.py
=============
Capa de acceso a datos (repositorio) para SQLite.
Contiene toda la lógica SQL separada de la interfaz gráfica.
"""

from __future__ import annotations

from datetime import date, datetime, time

from db_connection import DatabaseManager


class AsistenciaRepository:
    """Repositorio con los métodos de negocio del sistema de asistencia."""

    HORARIOS = {
        "MATUTINO": {"inicio": time(7, 0), "fin": time(11, 45)},
        "VESPERTINO": {"inicio": time(13, 0), "fin": time(17, 45)},
    }

    def __init__(self, db: DatabaseManager):
        self._db = db

    # ─────────────────────────────────────────────────────────
    # ESTUDIANTES
    # ─────────────────────────────────────────────────────────

    def buscar_estudiante(self, id_estudiante: str) -> dict | None:
        query = """
            SELECT id_estudiante, nombre, apellido, codigo_seccion, correo_encargado, activo
            FROM estudiantes
            WHERE id_estudiante = ?
              AND activo = 1
        """
        return self._db.obtener_uno(query, (id_estudiante.strip().upper(),))

    def registrar_estudiante(
        self,
        id_estudiante: str,
        nombre: str,
        apellido: str,
        codigo_seccion: str,
        correo_encargado: str = "",
    ) -> bool:
        query = """
            INSERT INTO estudiantes (
                id_estudiante,
                nombre,
                apellido,
                codigo_seccion,
                correo_encargado
            )
            VALUES (?, ?, ?, ?, ?)
        """
        return self._db.ejecutar_query(
            query,
            (
                str(id_estudiante).strip(),
                str(nombre).strip().title(),
                str(apellido).strip().title(),
                str(codigo_seccion).strip().upper(),
                str(correo_encargado).strip().lower(),
            ),
        )

    def actualizar_estudiante(
        self,
        id_estudiante_original: str,
        id_estudiante_nuevo: str,
        nombre: str,
        apellido: str,
        codigo_seccion: str,
        correo_encargado: str = "",
        activo: bool = True,
    ) -> bool:
        query = """
            UPDATE estudiantes
            SET id_estudiante = ?,
                nombre = ?,
                apellido = ?,
                codigo_seccion = ?,
                correo_encargado = ?,
                activo = ?
            WHERE id_estudiante = ?
        """
        return self._db.ejecutar_query(
            query,
            (
                str(id_estudiante_nuevo).strip(),
                str(nombre).strip().title(),
                str(apellido).strip().title(),
                str(codigo_seccion).strip().upper(),
                str(correo_encargado).strip().lower(),
                1 if activo else 0,
                str(id_estudiante_original).strip(),
            ),
        )

    def buscar_estudiante_por_id(self, id_estudiante: str) -> dict | None:
        query = """
            SELECT id_estudiante, nombre, apellido, codigo_seccion, correo_encargado, activo
            FROM estudiantes
            WHERE id_estudiante = ?
        """
        return self._db.obtener_uno(query, (id_estudiante.strip(),))

    def eliminar_estudiante(self, id_estudiante: str) -> bool:
        query = """
            UPDATE estudiantes
            SET activo = 0
            WHERE id_estudiante = ?
        """
        return self._db.ejecutar_query(query, (str(id_estudiante).strip(),))

    def obtener_estudiantes(
        self,
        codigo_seccion: str | None = None,
        incluir_inactivos: bool = False,
    ) -> list[dict]:
        query = """
            SELECT
                id_estudiante,
                nombre,
                apellido,
                codigo_seccion,
                correo_encargado,
                activo,
                fecha_registro
            FROM estudiantes
        """
        filtros = []
        params: list[object] = []

        if codigo_seccion and codigo_seccion != "TODAS":
            filtros.append("codigo_seccion = ?")
            params.append(codigo_seccion.strip().upper())

        if not incluir_inactivos:
            filtros.append("activo = 1")

        if filtros:
            query += " WHERE " + " AND ".join(filtros)

        query += " ORDER BY codigo_seccion, apellido, nombre"
        return self._db.obtener_todos(query, tuple(params))

    # ─────────────────────────────────────────────────────────
    # ASISTENCIA
    # ─────────────────────────────────────────────────────────

    def determinar_tipo_evento(self, id_estudiante: str) -> str | None:
        query = """
            SELECT tipo_evento
            FROM asistencia
            WHERE id_estudiante = ?
              AND fecha = ?
            ORDER BY id_asistencia ASC
        """
        movimientos = self._db.obtener_todos(query, (id_estudiante, date.today().isoformat()))

        tipos = [mov["tipo_evento"] for mov in movimientos]
        if "INGRESO" not in tipos:
            return "INGRESO"
        if "SALIDA" not in tipos:
            return "SALIDA"
        return None

    def obtener_estado_estudiante_hoy(self, id_estudiante: str) -> str:
        query = """
            SELECT tipo_evento
            FROM asistencia
            WHERE id_estudiante = ?
              AND fecha = ?
            ORDER BY id_asistencia DESC
            LIMIT 1
        """
        ultimo = self._db.obtener_uno(query, (id_estudiante, date.today().isoformat()))
        if ultimo is None or ultimo["tipo_evento"] == "SALIDA":
            return "FUERA"
        return "DENTRO"

    def registrar_movimiento(self, id_estudiante: str) -> dict | None:
        ahora = datetime.now()
        tipo_evento = self.determinar_tipo_evento(id_estudiante)
        if tipo_evento is None:
            return {
                "bloqueado": True,
                "id_estudiante": id_estudiante,
                "estado_actual": self.obtener_estado_estudiante_hoy(id_estudiante),
                "mensaje": "Este estudiante ya registró su entrada y salida de hoy.",
            }

        fecha = ahora.date().isoformat()
        hora = ahora.strftime("%H:%M:%S")
        turno, estado_alerta, detalle_alerta = self._evaluar_alerta(tipo_evento, ahora.time())

        query = """
            INSERT INTO asistencia (
                id_estudiante,
                fecha,
                hora,
                tipo_evento,
                turno,
                estado_alerta,
                detalle_alerta
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """
        exito = self._db.ejecutar_query(
            query,
            (id_estudiante, fecha, hora, tipo_evento, turno, estado_alerta, detalle_alerta),
        )

        if not exito:
            return None

        return {
            "id_estudiante": id_estudiante,
            "fecha": ahora.strftime("%d/%m/%Y"),
            "hora": hora,
            "tipo_evento": tipo_evento,
            "turno": turno,
            "estado_alerta": estado_alerta,
            "detalle_alerta": detalle_alerta,
            "estado_actual": "DENTRO" if tipo_evento == "INGRESO" else "FUERA",
        }

    def obtener_ultimos_movimientos(self, limite: int = 50) -> list[dict]:
        query = """
            SELECT
                a.id_asistencia,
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
            WHERE a.fecha = ?
            ORDER BY a.hora DESC, a.id_asistencia DESC
            LIMIT ?
        """
        filas = self._db.obtener_todos(query, (date.today().isoformat(), limite))
        for fila in filas:
            fila["fecha"] = self._formatear_fecha(fila["fecha"])
        return filas

    def obtener_historial_completo(self, limite: int = 200) -> list[dict]:
        query = """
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
            ORDER BY a.fecha DESC, a.hora DESC, a.id_asistencia DESC
            LIMIT ?
        """
        filas = self._db.obtener_todos(query, (limite,))
        for fila in filas:
            fila["fecha"] = self._formatear_fecha(fila["fecha"])
        return filas

    def obtener_reporte_movimientos(self) -> list[dict]:
        query = """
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
            ORDER BY a.fecha DESC, a.hora DESC, a.id_asistencia DESC
        """
        filas = self._db.obtener_todos(query)
        for fila in filas:
            fila["fecha"] = self._formatear_fecha(fila["fecha"])
        return filas

    def obtener_resumen_hoy(self) -> dict:
        query = """
            SELECT
                SUM(CASE WHEN tipo_evento = 'INGRESO' THEN 1 ELSE 0 END) AS total_ingresos,
                SUM(CASE WHEN tipo_evento = 'SALIDA' THEN 1 ELSE 0 END) AS total_salidas
            FROM asistencia
            WHERE fecha = ?
        """
        resultado = self._db.obtener_uno(query, (date.today().isoformat(),)) or {}
        ingresos = int(resultado.get("total_ingresos") or 0)
        salidas = int(resultado.get("total_salidas") or 0)
        return {
            "ingresos": ingresos,
            "salidas": salidas,
            "presentes": self.obtener_presentes_hoy(),
        }

    def _evaluar_alerta(self, tipo_evento: str, hora_actual: time) -> tuple[str, str, str]:
        turno = self._determinar_turno(hora_actual)
        horario = self.HORARIOS[turno]

        if tipo_evento == "INGRESO" and hora_actual < horario["inicio"]:
            return (
                turno,
                "ENTRADA TEMPRANA",
                f"Entrada antes de las {horario['inicio'].strftime('%H:%M')}",
            )

        if tipo_evento == "INGRESO" and hora_actual > horario["inicio"]:
            return (
                turno,
                "ENTRADA TARDIA",
                f"Entrada despues de las {horario['inicio'].strftime('%H:%M')}",
            )

        if tipo_evento == "SALIDA" and hora_actual < horario["fin"]:
            return (
                turno,
                "SALIDA TEMPRANA",
                f"Salida antes de las {horario['fin'].strftime('%H:%M')}",
            )

        if tipo_evento == "SALIDA" and hora_actual > horario["fin"]:
            return (
                turno,
                "SALIDA TARDIA",
                f"Salida despues de las {horario['fin'].strftime('%H:%M')}",
            )

        return turno, "NORMAL", "Dentro del horario"

    def _determinar_turno(self, hora_actual: time) -> str:
        if hora_actual < time(12, 30):
            return "MATUTINO"
        return "VESPERTINO"

    def obtener_presentes_hoy(self) -> int:
        query = """
            SELECT COUNT(*) AS total_presentes
            FROM (
                SELECT a.id_estudiante, a.tipo_evento
                FROM asistencia a
                INNER JOIN (
                    SELECT id_estudiante, MAX(id_asistencia) AS id_asistencia
                    FROM asistencia
                    WHERE fecha = ?
                    GROUP BY id_estudiante
                ) ultimos ON ultimos.id_asistencia = a.id_asistencia
            ) x
            WHERE x.tipo_evento = 'INGRESO'
        """
        resultado = self._db.obtener_uno(query, (date.today().isoformat(),)) or {}
        return int(resultado.get("total_presentes") or 0)

    def obtener_estadisticas_generales(self) -> dict:
        resumen_estudiantes = self._db.obtener_uno(
            """
            SELECT
                COUNT(*) AS total_estudiantes,
                SUM(CASE WHEN activo = 1 THEN 1 ELSE 0 END) AS activos,
                SUM(CASE WHEN activo = 0 THEN 1 ELSE 0 END) AS inactivos
            FROM estudiantes
            """,
        ) or {}

        resumen_hoy = self._db.obtener_uno(
            """
            SELECT
                SUM(CASE WHEN tipo_evento = 'INGRESO' THEN 1 ELSE 0 END) AS ingresos,
                SUM(CASE WHEN tipo_evento = 'SALIDA' THEN 1 ELSE 0 END) AS salidas
            FROM asistencia
            WHERE fecha = ?
            """,
            (date.today().isoformat(),),
        ) or {}

        secciones = self._db.obtener_todos(
            """
            SELECT
                codigo_seccion,
                COUNT(*) AS total_estudiantes,
                SUM(CASE WHEN activo = 1 THEN 1 ELSE 0 END) AS activos
            FROM estudiantes
            GROUP BY codigo_seccion
            ORDER BY codigo_seccion
            """
        )

        asistencia_por_seccion = self._db.obtener_todos(
            """
            SELECT
                e.codigo_seccion,
                SUM(CASE WHEN a.tipo_evento = 'INGRESO' THEN 1 ELSE 0 END) AS ingresos,
                SUM(CASE WHEN a.tipo_evento = 'SALIDA' THEN 1 ELSE 0 END) AS salidas
            FROM asistencia a
            INNER JOIN estudiantes e ON a.id_estudiante = e.id_estudiante
            WHERE a.fecha = ?
            GROUP BY e.codigo_seccion
            ORDER BY e.codigo_seccion
            """,
            (date.today().isoformat(),),
        )

        return {
            "total_estudiantes": int(resumen_estudiantes.get("total_estudiantes") or 0),
            "activos": int(resumen_estudiantes.get("activos") or 0),
            "inactivos": int(resumen_estudiantes.get("inactivos") or 0),
            "ingresos_hoy": int(resumen_hoy.get("ingresos") or 0),
            "salidas_hoy": int(resumen_hoy.get("salidas") or 0),
            "presentes_hoy": self.obtener_presentes_hoy(),
            "secciones": secciones,
            "asistencia_por_seccion": asistencia_por_seccion,
        }

    @staticmethod
    def _formatear_fecha(fecha: str) -> str:
        try:
            return datetime.fromisoformat(fecha).strftime("%d/%m/%Y")
        except ValueError:
            return fecha
