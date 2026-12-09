"""
tests/test_impresion_externa.py
Switch "Impresión externa" de cada producto (pedido de Bruno, 2026-12-09):
la tela se imprime fuera de la oficina, así que no sale de ningún rollo. Se
cobra igual, con el valor fijo del textil; al aprobar no se pide stock, no se
descuenta ningún rollo, la OP no lleva RollosUsados y el reporte no cuenta
nada. El dato viaja en el JSON del producto como "ImpresionExterna".

Correr con:  python -m unittest tests.test_impresion_externa -v
"""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import core.precios_textiles as precios_textiles
import core.repositorio_cotizaciones as repo_cot
import core.repositorio_inventario as repo_inv
import core.repositorio_ops as repo_ops
from core.presentar_op import _fila_producto
from tests.test_aprobar_cotizacion_materiales import _ConRutasTemporales, _cotizacion
from ui.api_cotizacion import _interno_a_frontend, _producto_a_interno


def _externa(cotizacion: dict) -> dict:
    for p in cotizacion["productos"]:
        p["ImpresionExterna"] = True
    return cotizacion


class TestGuardarYLeer(unittest.TestCase):

    def test_viaja_del_frontend_al_json_y_de_vuelta(self):
        frontend = {"tipo": "estandar", "producto": "Pendón", "textil": "TelaTest",
                    "ancho": "1", "alto": "2", "cantidad": "1", "externa": True}
        interno = _producto_a_interno(frontend)
        self.assertTrue(interno["impresion_externa"])

        json_p = repo_cot.mapear_producto(interno)
        self.assertIs(json_p["ImpresionExterna"], True)

        de_vuelta = _interno_a_frontend(repo_cot.producto_desde_json(json_p))
        self.assertIs(de_vuelta["externa"], True)

    def test_backlight_tambien(self):
        frontend = {"tipo": "backlight", "tela": "TelaTest", "ancho": "1", "alto": "2",
                    "cantidad": "1", "externa": True}
        json_p = repo_cot.mapear_producto(_producto_a_interno(frontend))
        self.assertIs(json_p["ImpresionExterna"], True)
        self.assertIs(_interno_a_frontend(repo_cot.producto_desde_json(json_p))["externa"], True)

    def test_un_producto_de_siempre_se_guarda_igual_que_antes(self):
        frontend = {"tipo": "estandar", "producto": "Pendón", "textil": "TelaTest",
                    "ancho": "1", "alto": "2", "cantidad": "1", "externa": False}
        json_p = repo_cot.mapear_producto(_producto_a_interno(frontend))
        self.assertNotIn("ImpresionExterna", json_p)
        self.assertIs(_interno_a_frontend(repo_cot.producto_desde_json(json_p))["externa"], False)


class TestInventario(_ConRutasTemporales):

    def test_no_pide_stock(self):
        # Sin un solo rollo de TelaTest: impreso afuera, igual se puede aprobar.
        internos = [repo_cot.producto_desde_json(p) for p in _externa(_cotizacion(4210))["productos"]]
        self.assertEqual(repo_inv.calcular_faltantes(internos), [])
        self.assertEqual(repo_inv.metros_necesarios(internos), {})

    def test_aprobar_no_descuenta_ni_asigna_rollo(self):
        rollo = repo_inv.crear_rollo("TelaTest", 100)
        repo_cot.guardar_cotizacion(_externa(_cotizacion(4210)))

        self.assertEqual(self.api.aprobar_cotizacion(4210, "2026-12-09", "2026-12-15"), {"ok": True})

        self.assertEqual(repo_inv.obtener_rollo(rollo["id"])["metros_restantes"], 100)
        self.assertEqual(repo_inv.obtener_rollo(rollo["id"])["usos"], [])
        op = repo_ops.cargar_op(4210)
        self.assertNotIn("RollosUsados", op["productos"][0])
        self.assertIs(op["productos"][0]["ImpresionExterna"], True)

    def test_mezclado_solo_descuenta_los_de_la_oficina(self):
        rollo = repo_inv.crear_rollo("TelaTest", 100)
        cot = _cotizacion(4210, ancho=1.5, alto=10.0)
        afuera = dict(cot["productos"][0], ImpresionExterna=True)
        cot["productos"].append(afuera)
        repo_cot.guardar_cotizacion(cot)

        self.api.aprobar_cotizacion(4210, "2026-12-09", "2026-12-15")

        # Solo el primero: 10 m + 1 de margen de tensión.
        self.assertEqual(repo_inv.obtener_rollo(rollo["id"])["metros_restantes"], 89.0)
        op = repo_ops.cargar_op(4210)
        self.assertIn("RollosUsados", op["productos"][0])
        self.assertNotIn("RollosUsados", op["productos"][1])


class TestPrecio(unittest.TestCase):

    def test_por_rollo_impreso_afuera_vale_el_fijo(self):
        ajustes = {"modo": "rollo", "textiles": [{"nombre": "TelaTest", "cobro": "rollo", "valor": 5000}]}
        rollo = {"id": "0001", "nombre_textil": "TelaTest", "metros_restantes": 100,
                 "estado": "activo", "valor": 9000}
        producto = {"producto": "Pendón", "textil": "TelaTest", "estructuras": [], "terminaciones": [],
                    "impresion": "Cara única", "ancho": 1.5, "alto": 2.0, "cantidad": 1}
        with mock.patch.dict("core.repositorio.TEXTILES_ANCHOS", {"TelaTest": 1.5}, clear=True), \
             mock.patch("core.repositorio_inventario.listar_rollos", lambda: [rollo]), \
             mock.patch("core.repositorio_inventario._inventario_habilitado", lambda: True), \
             mock.patch("core.catalogo.nombre_textil", lambda n: n):
            valor = precios_textiles.valorizador(ajustes)
            self.assertEqual(valor(producto), 9000)
            self.assertEqual(valor({**producto, "impresion_externa": True}), 5000)
            self.assertEqual(valor.detalle({**producto, "impresion_externa": True})["origen"], "fijo")


class TestOpImpresa(unittest.TestCase):

    def test_la_fila_lo_dice(self):
        p = _cotizacion(4210)["productos"][0]
        interno = repo_cot.producto_desde_json(p)
        with mock.patch.dict("core.repositorio.TEXTILES_ANCHOS", {"TelaTest": 1.5}, clear=True):
            self.assertNotIn("Impresión externa", _fila_producto(p, interno)[0])
            p["ImpresionExterna"] = True
            self.assertIn("Impresión externa", _fila_producto(p, repo_cot.producto_desde_json(p))[0])


if __name__ == "__main__":
    unittest.main()
