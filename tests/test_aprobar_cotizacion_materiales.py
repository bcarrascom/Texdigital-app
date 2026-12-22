"""
tests/test_aprobar_cotizacion_materiales.py
Integración de punta a punta del enganche Inventario <-> aprobación de
cotizaciones (feature de 2026-08-29, ver ui/dialogo_aprobar.py y
ui/api_ver_cotizacion.py::aprobar_cotizacion/verificar_materiales):

  - Aprobar con stock suficiente: crea la OP, mueve la cotización a
    Historial, Y descuenta los metros lineales correspondientes de
    Inventario (core.repositorio_inventario.consumir_para_op).
  - Aprobar con stock insuficiente: NO crea la OP, NO mueve la
    cotización, NO toca el stock — devuelve {"ok": False, "faltantes": [...]}.
  - ApiCotizacion.verificar_materiales: mismo cálculo, pero sobre un
    borrador (productos del frontend) todavía sin guardar — el aviso de
    nueva-cotizacion.html.

Usa carpetas temporales para cotizaciones, OPs e inventario (mock de
_ruta_base en cada módulo) y un catálogo de anchos de
textil fijo — no toca Dropbox ni AppData reales, y no depende del
contenido real de recursos/textiles.json.

Correr con:  python -m unittest tests.test_aprobar_cotizacion_materiales -v
"""

import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import core.repositorio_cotizaciones as repo_cot
import core.repositorio_inventario as repo_inv
import core.repositorio_materiales as repo_mat
import core.repositorio_ops as repo_ops
import core.reportes_inventario as reportes
from ui.api_ver_cotizacion import ApiVerCotizacion
from ui.api_cotizacion import ApiCotizacion
from ui.dialogo_recotizar import recotizar_op

_ANCHOS = {"TelaTest": 1.5}


def _cotizacion(numero, ancho=1.5, alto=10.0, cantidad=1):
    return {
        "Cotizacion": numero,
        "Empresa": f"Empresa {numero}",
        "Fecha": "20/08/2026",
        "RUT": "", "Razon Social": "", "Contacto": "", "Email": "",
        "Descuento": 0.0, "Condicion de pago": "", "Descripcion": "",
        "Neto": 0, "NetoTotal": 0, "IVA": 0, "Total": 0,
        "productos": [{
            "producto": "Pendón", "Tela": "TelaTest",
            "Estructuras": [], "Terminaciones": [], "Impresion": "Cara única",
            "Ancho": ancho, "Alto": alto, "Cantidad": cantidad,
            "Tema": "", "Obs": "",
        }],
    }


class _ConRutasTemporales(unittest.TestCase):
    """Aísla los TRES almacenamientos que toca aprobar_cotizacion: la
    cotización en sí, la OP que se crea, y el stock de Inventario."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)

        self._parches = [
            mock.patch.object(repo_cot, "_ruta_base", lambda: base / "Cotizaciones"),
            mock.patch.object(repo_ops, "_ruta_base", lambda: base / "OPs"),
            mock.patch.object(repo_inv, "_ruta_base", lambda: base / "Inventario"),
            mock.patch.object(repo_mat, "_ruta_base", lambda: base / "Inventario"),
            mock.patch.object(reportes, "_ruta_base", lambda: base / "Inventario"),
            mock.patch.dict("core.repositorio.TEXTILES_ANCHOS", _ANCHOS, clear=True),
        ]
        for p in self._parches:
            p.start()
            self.addCleanup(p.stop)
        repo_cot._migradas.clear()
        repo_ops._migradas.clear()

        self.api = ApiVerCotizacion()


class TestAprobarDividiendoEntreRollos(_ConRutasTemporales):
    """Ningún rollo alcanza solo, pero repartiendo las unidades sí (pedido
    de Bruno, 2026-12-22): no bloquea, se pregunta, y se aprueba dividido."""

    def setUp(self):
        super().setUp()
        self.a = repo_inv.crear_rollo("TelaTest", 55)
        self.b = repo_inv.crear_rollo("TelaTest", 55)
        repo_cot.guardar_cotizacion(_cotizacion(4220, alto=10.0, cantidad=9))   # 91 m

    def test_el_chequeo_previo_no_bloquea_y_propone_la_division(self):
        self.assertEqual(self.api.verificar_materiales(4220), [])
        division = self.api.division_rollos(4220)
        self.assertEqual(len(division), 1)
        self.assertEqual(division[0]["producto"], "Pendón")
        self.assertEqual([pt["unidades"] for pt in division[0]["partes"]], [5, 4])

    def test_sin_aceptar_la_division_no_aprueba(self):
        r = self.api.aprobar_cotizacion(4220, "2026-12-22", "2026-12-30")
        self.assertFalse(r["ok"])
        self.assertEqual(len(r["faltantes"]), 1)
        self.assertIsNone(repo_ops.cargar_op(4220))

    def test_aceptandola_aprueba_y_graba_los_dos_rollos(self):
        r = self.api.aprobar_cotizacion(4220, "2026-12-22", "2026-12-30", None, None, True)
        self.assertTrue(r["ok"])
        usados = repo_ops.cargar_op(4220)["productos"][0]["RollosUsados"]
        self.assertEqual([(u["unidades"], u["metros"]) for u in usados], [(5, 51.0), (4, 41.0)])
        self.assertEqual(repo_inv.stock_por_textil()["TelaTest"], 18.0)


class TestAprobarConStockSuficiente(_ConRutasTemporales):

    def test_aprobar_devuelve_ok(self):
        repo_inv.crear_rollo("TelaTest", 100)
        repo_cot.guardar_cotizacion(_cotizacion(4210))

        resultado = self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertEqual(resultado, {"ok": True})

    def test_aprobar_crea_la_op_y_archiva_la_cotizacion(self):
        repo_inv.crear_rollo("TelaTest", 100)
        repo_cot.guardar_cotizacion(_cotizacion(4210))

        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertIsNotNone(repo_ops.cargar_op(4210))
        self.assertIsNone(repo_cot.cargar_cotizacion(4210))  # ya no está activa

    def test_aprobar_descuenta_el_stock_correcto(self):
        # necesita ml = alto (10) porque ancho tela == ancho producto == 1.5,
        # + 1 de MARGEN_TENSION_ML (core.repositorio_inventario) = 11
        repo_inv.crear_rollo("TelaTest", 100)
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=1))

        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        stock = repo_inv.stock_por_textil()
        self.assertEqual(stock["TelaTest"], 89.0)

    def test_aprobar_graba_que_rollo_le_toco_a_cada_producto(self):
        # El panel de producción (display_op.html) lee esto directo del
        # JSON de la OP — no recalcula nada, la asignación se decide acá,
        # una sola vez, priorizando el rollo más chico (ver
        # core.repositorio_inventario.consumir_para_op).
        rollo_chico = repo_inv.crear_rollo("TelaTest", 3)
        repo_inv.crear_rollo("TelaTest", 100)
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=2.0, cantidad=1))  # necesita 2+1=3

        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        op = repo_ops.cargar_op(4210)
        self.assertEqual(op["productos"][0]["RollosUsados"], [{"id": rollo_chico["id"], "metros": 3.0}])

    def test_dos_aprobaciones_concurrentes_de_la_misma_cotizacion_no_descuentan_el_doble(self):
        # Reproduce el bug real (OP 1001, rollo Taslan: se descontaron 4 m
        # en vez de 2) — pywebview corre cada llamada JS→Python en su
        # propio hilo, sin cola ni serialización propia, así que dos clicks
        # casi simultáneos en "Aprobar" corrían aprobar_cotizacion() en
        # paralelo. self._lock_aprobar (ver ApiVerCotizacion.__init__) debe
        # serializarlas: la segunda tiene que encontrar la cotización ya
        # archivada y no tocar stock — un Barrier fuerza a los dos hilos a
        # arrancar en el mismo instante para no depender del timing real.
        repo_inv.crear_rollo("TelaTest", 100)
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=1))  # necesita 10+1=11

        barrera = threading.Barrier(2)
        resultados = [None, None]

        def _aprobar(i):
            barrera.wait()
            resultados[i] = self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        hilos = [threading.Thread(target=_aprobar, args=(i,)) for i in range(2)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()

        # Una sola aprobación tiene que haber pasado — la otra la encuentra
        # ya archivada (cargar_cotizacion da None) y corta sin tocar nada.
        self.assertEqual(sorted(r["ok"] for r in resultados), [False, True])
        self.assertEqual(repo_inv.stock_por_textil()["TelaTest"], 89.0)  # 100 - 11, UNA sola vez
        self.assertEqual(len(repo_inv.obtener_rollo(repo_inv.listar_rollos()[0]["id"])["usos"]), 1)


class TestReportesAlAprobarYRecotizar(_ConRutasTemporales):
    """Aprobar actualiza el reporte del mes en el momento; recotizar
    devuelve el consumo al stock y el reporte deja de contarlo."""

    def _textil_del_mes(self):
        hoy = reportes.date.today()
        reporte = reportes.obtener_reporte(hoy.year, hoy.month)
        return next(f for f in reporte["textiles"] if f["nombre"] == "TelaTest")

    def test_aprobar_guarda_el_consumo_en_el_reporte_del_mes(self):
        repo_inv.crear_rollo("TelaTest", 100, valor=1000.0)
        with mock.patch.dict("core.repositorio.TEXTILES_VALORES", {"TelaTest": 1200.0}):
            repo_cot.guardar_cotizacion(_cotizacion(4210, alto=10.0))
            self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")
        fila = self._textil_del_mes()
        self.assertEqual(fila["usado"], 11.0)                  # 10 ML + 1 de tensión
        # Lo vendido es lo que COBRÓ la cotización (10 ML × $1.200), no los
        # metros que salieron × el valor del rollo (decisión de Bruno, 2026-10-26),
        # en sus cuatro formas. Con 15 m² impresos le toca el 5 % de descuento por
        # volumen, y el IVA es 19 %.
        consumo = repo_inv.listar_rollos()[0]["usos"][0]
        self.assertEqual(consumo["cobrado"], {"sin_iva": 12000.0, "sin_iva_con_descuento": 11400.0,
                                              "con_iva": 14280.0, "con_iva_con_descuento": 13566.0})
        self.assertEqual(fila["valores_vendidos"], consumo["cobrado"])
        self.assertEqual(fila["valor_vendido"], 11400.0)   # por defecto: sin IVA, con descuento

    def test_recotizar_devuelve_la_tela_y_revierte_el_reporte(self):
        r = repo_inv.crear_rollo("TelaTest", 100, valor=1000.0)
        repo_cot.guardar_cotizacion(_cotizacion(4210, alto=10.0))
        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertTrue(recotizar_op(4210))

        rollo = repo_inv.obtener_rollo(r["id"])
        self.assertEqual(rollo["metros_restantes"], 100.0)
        self.assertTrue(rollo["usos"][0]["revertido"])
        fila = self._textil_del_mes()
        self.assertEqual((fila["usado"], fila["valor_vendido"], fila["restante"]), (0.0, 0.0, 100.0))
        # Vuelve a cotizaciones sin la asignación de rollos de la aprobación.
        self.assertNotIn("RollosUsados", repo_cot.cargar_cotizacion(4210)["productos"][0])

    def test_aprobar_de_nuevo_despues_de_recotizar_consume_una_sola_vez(self):
        repo_inv.crear_rollo("TelaTest", 100, valor=1000.0)
        repo_cot.guardar_cotizacion(_cotizacion(4210, alto=10.0))
        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")
        recotizar_op(4210)
        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")
        self.assertEqual(repo_inv.stock_por_textil()["TelaTest"], 89.0)
        self.assertEqual(self._textil_del_mes()["usado"], 11.0)


class TestAprobarConStockInsuficiente(_ConRutasTemporales):

    def test_aprobar_devuelve_faltantes_sin_aprobar(self):
        repo_inv.crear_rollo("TelaTest", 5)  # necesita 10+1 (margen), hay 5
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=1))

        resultado = self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertFalse(resultado["ok"])
        self.assertEqual(len(resultado["faltantes"]), 1)
        self.assertEqual(resultado["faltantes"][0]["textil"], "TelaTest")
        # "faltante" es el necesario COMPLETO del producto sin cubrir (11),
        # no la resta 11-5=6 — desde que un producto no se reparte entre
        # rollos (pedido de Bruno, 2026-09-15), el único rollo (5m) no
        # alcanza a cubrir nada de los 11 que hacen falta por sí solo.
        self.assertAlmostEqual(resultado["faltantes"][0]["faltante"], 11.0)

    def test_aprobar_bloqueado_no_crea_op_ni_toca_stock(self):
        repo_inv.crear_rollo("TelaTest", 5)
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=1))

        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertIsNone(repo_ops.cargar_op(4210))
        self.assertIsNotNone(repo_cot.cargar_cotizacion(4210))  # sigue activa
        self.assertEqual(repo_inv.stock_por_textil()["TelaTest"], 5.0)  # intacto

    def test_verificar_materiales_del_boton_aprobar_da_lo_mismo_que_el_bloqueo(self):
        repo_inv.crear_rollo("TelaTest", 5)
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=1))

        faltantes = self.api.verificar_materiales(4210)

        self.assertEqual(len(faltantes), 1)
        self.assertEqual(faltantes[0]["textil"], "TelaTest")

    def test_cotizacion_inexistente_no_revienta(self):
        resultado = self.api.aprobar_cotizacion(9999, "2026-08-29", "2026-09-15")
        self.assertEqual(resultado, {"ok": False, "faltantes": []})


class TestAprobarConInventarioApagado(_ConRutasTemporales):
    """Pedido de Bruno (2026-09-16): sacar un release con el módulo
    Inventario todavía pausado (core.config.MODULOS_HABILITADOS) no puede
    dejar sin poder aprobar cotizaciones — con el módulo apagado, la
    aprobación tiene que funcionar exactamente como si Inventario no
    existiera, sin importar cuánto (o cuán poco) stock haya cargado."""

    def setUp(self):
        super().setUp()
        self._parche_modulo = mock.patch.dict(
            "core.config.MODULOS_HABILITADOS", {"inventario": False},
        )
        self._parche_modulo.start()
        self.addCleanup(self._parche_modulo.stop)

    def test_aprueba_sin_ningun_rollo_cargado(self):
        # Sin el parche de arriba, esto sería justo el caso bloqueado de
        # TestAprobarConStockInsuficiente — apagado, tiene que aprobar
        # igual.
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=1))

        resultado = self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertEqual(resultado, {"ok": True})
        self.assertIsNotNone(repo_ops.cargar_op(4210))

    def test_no_escribe_rollosusados_en_la_op(self):
        repo_inv.crear_rollo("TelaTest", 100)
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=1))

        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        op = repo_ops.cargar_op(4210)
        self.assertNotIn("RollosUsados", op["productos"][0])

    def test_no_toca_stock_aunque_haya_rollos(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=1))

        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertEqual(repo_inv.obtener_rollo(r["id"])["metros_restantes"], 100.0)

    def test_verificar_materiales_del_boton_aprobar_no_bloquea(self):
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=1))
        self.assertEqual(self.api.verificar_materiales(4210), [])


class TestVerificarMaterialesDeBorrador(_ConRutasTemporales):
    """ApiCotizacion.verificar_materiales — el aviso de nueva-cotizacion.html,
    sobre productos del FRONTEND (todavía no guardados como cotización)."""

    def setUp(self):
        super().setUp()
        self.api_cot = ApiCotizacion()

    def _producto_frontend(self, ancho="1,5", alto="10", cantidad="1"):
        return {
            "tipo": "estandar", "producto": "Pendón", "textil": "TelaTest",
            "impresion": "Cara única", "estructuras": [], "terminaciones": [],
            "ancho": ancho, "alto": alto, "cantidad": cantidad,
            "tema": "", "obs": "",
        }

    def test_borrador_con_stock_suficiente_no_reporta_nada(self):
        repo_inv.crear_rollo("TelaTest", 100)
        faltantes = self.api_cot.verificar_materiales([self._producto_frontend()])
        self.assertEqual(faltantes, [])

    def test_borrador_con_stock_insuficiente_reporta_faltante(self):
        repo_inv.crear_rollo("TelaTest", 5)
        faltantes = self.api_cot.verificar_materiales([self._producto_frontend()])
        self.assertEqual(len(faltantes), 1)
        self.assertEqual(faltantes[0]["textil"], "TelaTest")

    def test_producto_incompleto_sin_medidas_no_cuenta(self):
        # ancho/alto/cantidad vacíos -> se ignora (todavía no se cargó nada)
        incompleto = self._producto_frontend(ancho="", alto="", cantidad="")
        faltantes = self.api_cot.verificar_materiales([incompleto])
        self.assertEqual(faltantes, [])


class TestAprobarConsumeMateriales(_ConRutasTemporales):
    """Enganche con core.repositorio_materiales.consumir_para_op (pedido de
    Bruno, 2026-09-27): al aprobar, además de los rollos, se descuentan
    los materiales no textiles con tipo_consumo asociados al producto."""

    def test_material_fijo_por_producto_se_descuenta_solo(self):
        repo_inv.crear_rollo("TelaTest", 100)
        material = repo_mat.ingresar_material(
            "Ojal", 50, "unidad", tipo_consumo="fijo_por_producto",
            consumo_parametros={"n": 4}, productos_asociados=["Pendón"],
        )
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=3))

        resultado = self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertEqual(resultado, {"ok": True})
        actualizado = repo_mat.obtener_material(material["id"])
        self.assertEqual(actualizado["cantidad"], 50 - 4 * 3)
        consumos = [h for h in actualizado["historial"] if h["tipo"] == "consumo"]
        self.assertEqual(len(consumos), 1)
        self.assertEqual(consumos[0]["numero_op"], 4210)

    def test_material_sin_asociacion_no_se_toca(self):
        repo_inv.crear_rollo("TelaTest", 100)
        material = repo_mat.ingresar_material("Ojal", 50, "unidad")
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=3))

        self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertEqual(repo_mat.obtener_material(material["id"])["cantidad"], 50)

    def test_material_manual_sin_monto_no_se_toca(self):
        repo_inv.crear_rollo("TelaTest", 100)
        material = repo_mat.ingresar_material(
            "Bastidor", 20, "unidad", tipo_consumo="manual", productos_asociados=["Pendón"],
        )
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=3))

        resultado = self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertEqual(resultado, {"ok": True})
        self.assertEqual(repo_mat.obtener_material(material["id"])["cantidad"], 20)

    def test_material_manual_con_monto_se_descuenta(self):
        repo_inv.crear_rollo("TelaTest", 100)
        material = repo_mat.ingresar_material(
            "Bastidor", 20, "unidad", tipo_consumo="manual", productos_asociados=["Pendón"],
        )
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=3))

        resultado = self.api.aprobar_cotizacion(
            4210, "2026-08-29", "2026-09-15", {material["id"]: 7},
        )

        self.assertEqual(resultado, {"ok": True})
        self.assertEqual(repo_mat.obtener_material(material["id"])["cantidad"], 13)

    def test_materiales_manuales_pendientes_lista_antes_de_aprobar(self):
        material = repo_mat.ingresar_material(
            "Bastidor", 20, "unidad", tipo_consumo="manual", productos_asociados=["Pendón"],
        )
        repo_mat.ingresar_material(
            "Ojal", 50, "unidad", tipo_consumo="fijo_por_producto",
            consumo_parametros={"n": 4}, productos_asociados=["Pendón"],
        )
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=3))

        pendientes = self.api.materiales_manuales_pendientes(4210)

        self.assertEqual(len(pendientes), 1)
        self.assertEqual(pendientes[0]["id"], material["id"])
        self.assertEqual(pendientes[0]["nombre"], "Bastidor")

    def test_bloqueo_por_stock_de_rollos_no_toca_materiales(self):
        repo_inv.crear_rollo("TelaTest", 5)  # insuficiente: necesita 11
        material = repo_mat.ingresar_material(
            "Ojal", 50, "unidad", tipo_consumo="fijo_por_producto",
            consumo_parametros={"n": 4}, productos_asociados=["Pendón"],
        )
        repo_cot.guardar_cotizacion(_cotizacion(4210, ancho=1.5, alto=10.0, cantidad=3))

        resultado = self.api.aprobar_cotizacion(4210, "2026-08-29", "2026-09-15")

        self.assertFalse(resultado["ok"])
        self.assertEqual(repo_mat.obtener_material(material["id"])["cantidad"], 50)


if __name__ == "__main__":
    unittest.main()
