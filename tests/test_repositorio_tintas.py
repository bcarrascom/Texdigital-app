"""
tests/test_repositorio_tintas.py
Verifica core/repositorio_tintas.py (tintas de Inventario, 2026-12-01):
compras y consumos registrados a mano, el costo promedio ponderado, las
fechas elegidas (un consumo del mes pasado registrado hoy), que la tinta
nunca quede en negativo, y su sección del reporte mensual, a costo.

Usa una carpeta temporal (mock de _ruta_base) — no toca Dropbox/AppData.

Correr con:  python -m unittest tests.test_repositorio_tintas -v
"""

import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import core.repositorio_inventario as repo_inv
import core.repositorio_materiales as repo_mat
import core.repositorio_tintas as repo
import core.reportes_inventario as reportes


class _ConRutaTemporal(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name) / "Inventario"
        for modulo in (repo, repo_inv, repo_mat, reportes):
            parche = mock.patch.object(modulo, "_ruta_base", lambda: base)
            parche.start()
            self.addCleanup(parche.stop)

    def estado(self, t):
        return repo.con_estado(repo.obtener_tinta(t["id"]))


class TestAltaYEdicion(_ConRutaTemporal):

    def test_crear_y_listar(self):
        repo.crear_tinta("Tinta cian", "litro")
        repo.crear_tinta("Tinta amarilla", "kilo")
        self.assertEqual([t["nombre"] for t in repo.listar_tintas()], ["Tinta amarilla", "Tinta cian"])

    def test_no_deja_repetir_el_nombre(self):
        repo.crear_tinta("Tinta cian")
        with self.assertRaises(ValueError):
            repo.crear_tinta("  tinta CIAN ")

    def test_editar_no_choca_consigo_misma(self):
        t = repo.crear_tinta("Tinta cian")
        repo.editar_tinta(t["id"], "Tinta cian", "kilo", "Proveedor X")
        self.assertEqual(repo.obtener_tinta(t["id"])["unidad"], "kilo")

    def test_unidad_invalida(self):
        with self.assertRaises(ValueError):
            repo.crear_tinta("Tinta cian", "galón")


class TestCostoPromedio(_ConRutaTemporal):

    def test_compras_y_consumo_a_costo_promedio(self):
        t = repo.crear_tinta("Tinta cian")
        repo.registrar_compra(t["id"], 10, 100_000, "01/11/2026")   # $10.000/L
        repo.registrar_compra(t["id"], 10, 140_000, "10/11/2026")   # $14.000/L → promedio $12.000
        repo.registrar_consumo(t["id"], 5, "20/11/2026")
        e = self.estado(t)
        self.assertEqual(e["cantidad"], 15)
        self.assertAlmostEqual(e["costo_unitario"], 12_000)
        self.assertAlmostEqual(e["valor"], 180_000)
        consumo = e["movimientos"][-1]
        self.assertAlmostEqual(consumo["valor"], 60_000)
        self.assertEqual((consumo["cantidad_anterior"], consumo["cantidad_nueva"]), (20, 15))

    def test_costo_unitario_en_vez_del_total(self):
        t = repo.crear_tinta("Tinta cian")
        repo.registrar_compra(t["id"], 4, costo_unitario=2_500, fecha="01/11/2026")
        self.assertEqual(repo.obtener_tinta(t["id"])["movimientos"][0]["costo_total"], 10_000)

    def test_la_compra_necesita_costo(self):
        t = repo.crear_tinta("Tinta cian")
        with self.assertRaises(ValueError):
            repo.registrar_compra(t["id"], 4, None, "01/11/2026")

    def test_cantidad_cero_no_se_registra(self):
        t = repo.crear_tinta("Tinta cian")
        with self.assertRaises(ValueError):
            repo.registrar_compra(t["id"], 0, 1000)


class TestFechasYNegativos(_ConRutaTemporal):

    def test_no_deja_gastar_mas_de_lo_comprado(self):
        t = repo.crear_tinta("Tinta cian")
        repo.registrar_compra(t["id"], 2, 20_000, "01/11/2026")
        with self.assertRaises(ValueError):
            repo.registrar_consumo(t["id"], 3, "15/11/2026")
        self.assertEqual(len(repo.obtener_tinta(t["id"])["movimientos"]), 1)

    def test_no_deja_gastar_antes_de_comprar(self):
        # Hay stock hoy, pero no el 01/11: la compra es del 10.
        t = repo.crear_tinta("Tinta cian")
        repo.registrar_compra(t["id"], 5, 50_000, "10/11/2026")
        with self.assertRaises(ValueError):
            repo.registrar_consumo(t["id"], 1, "01/11/2026")

    def test_un_consumo_con_fecha_anterior_cae_en_su_lugar(self):
        # Registrado después de una compra de diciembre, con fecha de noviembre:
        # se valoriza con el costo de noviembre, no con el promedio de hoy.
        t = repo.crear_tinta("Tinta cian")
        repo.registrar_compra(t["id"], 10, 100_000, "05/11/2026")   # $10.000/L
        repo.registrar_compra(t["id"], 10, 200_000, "01/12/2026")   # $20.000/L
        repo.registrar_consumo(t["id"], 4, "30/11/2026", "Consumo de noviembre")
        movs = self.estado(t)["movimientos"]
        self.assertEqual([m["tipo"] for m in movs], ["compra", "consumo", "compra"])
        self.assertAlmostEqual(movs[1]["valor"], 40_000)
        self.assertAlmostEqual(self.estado(t)["costo_unitario"], (60_000 + 200_000) / 16)

    def test_no_deja_borrar_una_compra_ya_gastada(self):
        t = repo.crear_tinta("Tinta cian")
        repo.registrar_compra(t["id"], 5, 50_000, "01/11/2026")
        repo.registrar_consumo(t["id"], 3, "15/11/2026")
        compra = repo.obtener_tinta(t["id"])["movimientos"][0]
        with self.assertRaises(ValueError):
            repo.eliminar_movimiento(t["id"], compra["id"])

    def test_borrar_un_movimiento_del_medio(self):
        t = repo.crear_tinta("Tinta cian")
        repo.registrar_compra(t["id"], 5, 50_000, "01/11/2026")
        repo.registrar_consumo(t["id"], 1, "05/11/2026")
        repo.registrar_consumo(t["id"], 2, "10/11/2026")
        primero = repo.obtener_tinta(t["id"])["movimientos"][1]
        repo.eliminar_movimiento(t["id"], primero["id"])
        self.assertEqual(self.estado(t)["cantidad"], 3)

    def test_fecha_del_input_date(self):
        t = repo.crear_tinta("Tinta cian")
        repo.registrar_compra(t["id"], 1, 1000, "2026-11-03")
        self.assertEqual(repo.obtener_tinta(t["id"])["movimientos"][0]["fecha"], "03/11/2026")


class TestReporte(_ConRutaTemporal):

    def setUp(self):
        super().setUp()
        t = repo.crear_tinta("Tinta cian", "litro")
        repo.registrar_compra(t["id"], 10, 100_000, "05/10/2026")   # octubre: $10.000/L
        repo.registrar_consumo(t["id"], 4, "31/10/2026")
        repo.registrar_compra(t["id"], 6, 96_000, "03/11/2026")     # 6 a $10.000 + 6 a $16.000 → $13.000
        repo.registrar_consumo(t["id"], 2, "20/11/2026")
        self.reporte = reportes.generar_reporte(2026, 11, hoy=date(2026, 12, 1))

    def test_la_fila_de_noviembre(self):
        fila, = self.reporte["tintas"]
        self.assertEqual((fila["nombre"], fila["unidad"]), ("Tinta cian", "L"))
        self.assertEqual((fila["inicial"], fila["ingresado"], fila["usado"], fila["restante"]), (6, 6, 2, 10))
        self.assertEqual(fila["valor_inicial"], 60_000)
        self.assertEqual(fila["valor_ingresado"], 96_000)
        self.assertEqual(fila["valor_usado"], 26_000)
        self.assertEqual(fila["valor_restante"], 130_000)

    def test_valor_inicial_mas_compras_menos_usado_da_el_restante(self):
        t = self.reporte["totales"]["tintas"]
        self.assertAlmostEqual(t["valor_inicial"] + t["valor_ingresado"] - t["valor_usado"], t["valor_restante"])

    def test_no_se_mezcla_con_el_valor_de_venta(self):
        self.assertEqual(self.reporte["totales"]["valor_restante"], 0)

    def test_un_consumo_registrado_tarde_cambia_el_mes_cerrado(self):
        # Diciembre ya empezó: noviembre se cerró. Registrar con fecha de
        # noviembre y recalcular (lo que hace la app, ver ui/api_inventario.py).
        with mock.patch.object(reportes, "_inventario_habilitado", lambda: True):
            reportes.actualizar_reportes(hoy=date(2026, 12, 1))
            self.assertTrue(reportes.obtener_reporte(2026, 11)["cerrado"])
            t = repo.listar_tintas()[0]
            repo.registrar_consumo(t["id"], 1, "30/11/2026")
            reportes.recalcular_desde(["30/11/2026"], hoy=date(2026, 12, 1))
        self.assertEqual(reportes.obtener_reporte(2026, 11)["tintas"][0]["usado"], 3)

    def test_el_primer_mes_cuenta_las_tintas(self):
        self.assertEqual(reportes._primer_mes_con_datos(), (2026, 10))


if __name__ == "__main__":
    unittest.main()
