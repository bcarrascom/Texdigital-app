"""
tests/test_repositorio_inventario.py
Verifica core/repositorio_inventario.py: alta/edición/decomiso de rollos
con ID autogenerado (secuencial, 4 dígitos, sin reusar IDs decomisionados)
y fecha de creación (backfill para rollos guardados antes de que existiera
el campo), metros_iniciales opcional al crear, ajustar_restante
(corrección manual absoluta, siempre logueada) y su deshacer (solo la
entrada más reciente — ver eliminar_ajuste), el cálculo de metros
necesarios/faltantes contra una cotización (conversión de área a metros
lineales para backlight, vía core/precios.py), y el consumo automático al
aprobar una cotización (consumir_para_op) — que prioriza el rollo con
MENOS metros restantes de cada textil (no el más viejo): pedido de Bruno
para forzar a terminar los rollos flacos que se acumulan en la oficina en
vez de siempre abrir uno nuevo.

Cada rollo es su propio archivo JSON (Activos/<id>.json,
Decomisionados/AAAA/MM/<id>.json — ver docstring del módulo). Usa una
carpeta temporal (mock de _ruta_base) — no toca Dropbox/AppData reales.
TEXTILES_ANCHOS también se mockea: core/precios.py lo importa por nombre
("from core.repositorio import TEXTILES_ANCHOS"), pero es el MISMO objeto
dict que core.repositorio.TEXTILES_ANCHOS (confirmado en vivo), así que un
solo mock.patch.dict sobre ese alcanza para los dos módulos — así los
metros necesarios no dependen del contenido real de recursos/textiles.json.

Correr con:  python -m unittest tests.test_repositorio_inventario -v
"""

import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import core.repositorio_inventario as repo_inv

_ANCHOS = {"TelaTest": 1.5, "Backlight Test": 1.48}


def _producto_estandar(textil="TelaTest", ancho=1.5, alto=10.0, cantidad=1, impresion="Cara única"):
    return {
        "producto": "Pendón", "textil": textil, "estructuras": [], "terminaciones": [],
        "impresion": impresion, "ancho": ancho, "alto": alto, "cantidad": cantidad,
        "tema": "", "obs": "",
    }


def _producto_backlight(tela="Backlight Test", ancho=1.0, alto=1.0, cantidad=1):
    return {
        "tela": tela, "caja": "Sin caja", "ancho": ancho, "alto": alto,
        "cantidad": cantidad, "tema": "", "obs": "",
    }


class _ConRutaTemporalYCatalogo(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name) / "Inventario"
        self._parche_ruta = mock.patch.object(repo_inv, "_ruta_base", lambda: base)
        self._parche_ruta.start()
        self.addCleanup(self._parche_ruta.stop)

        self._parche_anchos = mock.patch.dict("core.repositorio.TEXTILES_ANCHOS", _ANCHOS, clear=True)
        self._parche_anchos.start()
        self.addCleanup(self._parche_anchos.stop)

        # Que calcular_faltantes no lea el catalogo.json real (DropboxDev):
        # pisaría los anchos de arriba y el resultado dependería del orden.
        parche = mock.patch("core.catalogo.refrescar", lambda *a, **k: None)
        parche.start()
        self.addCleanup(parche.stop)


class TestCrearYEditarRollo(_ConRutaTemporalYCatalogo):

    def test_ids_autogenerados_secuenciales(self):
        r1 = repo_inv.crear_rollo("TelaTest", 100)
        r2 = repo_inv.crear_rollo("TelaTest", 50)
        self.assertEqual(r1["id"], "0001")
        self.assertEqual(r2["id"], "0002")

    def test_id_elegido_a_mano(self):
        # Pedido de Bruno (2026-11-04): se puede elegir el número, con o sin ceros.
        r = repo_inv.crear_rollo("TelaTest", 100, id_="42")
        self.assertEqual(r["id"], "0042")
        self.assertTrue((repo_inv.carpeta_activos() / "0042.json").exists())
        # El automático sigue al mayor.
        self.assertEqual(repo_inv.siguiente_id(), "0043")

    def test_los_numeros_desde_el_9000_no_mueven_el_automatico(self):
        # Los "NN" de la planilla de noviembre van desde el 9001 (Bruno, 2026-12-08).
        repo_inv.crear_rollo("TelaTest", 100, id_="42")
        repo_inv.crear_rollo("TelaTest", 100, id_="9001")
        self.assertEqual(repo_inv.siguiente_id(), "0043")
        # Y no se repiten: el 9001 ya está tomado.
        self.assertIsNotNone(repo_inv.validar_id("9001")[1])

    def test_id_elegido_no_se_repite(self):
        repo_inv.crear_rollo("TelaTest", 100, id_="0007")
        self.assertEqual(repo_inv.validar_id("7"), (None, "Ya existe el rollo #0007."))
        with self.assertRaises(ValueError):
            repo_inv.crear_rollo("TelaTest", 100, id_="7")

    def test_id_de_un_rollo_decomisionado_no_se_reusa(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_inv.decomisionar_rollo(r["id"])
        id_, error = repo_inv.validar_id(r["id"])
        self.assertIsNone(id_)
        self.assertIn("decomisionado", error)

    def test_id_invalido(self):
        for texto in ("", "abc", "0", "-3", "1.5", "10000", "²"):
            self.assertIsNone(repo_inv.validar_id(texto)[0], texto)
        self.assertEqual(repo_inv.validar_id(" #15 "), ("0015", None))

    def test_metros_iniciales_siempre_igual_a_restantes(self):
        # Ya no lo ingresa el usuario (pedido de Bruno, 2026-09-03) — un
        # rollo SIEMPRE entra completo, sin excepción.
        r = repo_inv.crear_rollo("TelaTest", 80)
        self.assertEqual(r["metros_iniciales"], 80.0)
        self.assertEqual(r["metros_restantes"], 80.0)

    def test_precio_compra_y_proveedor_quedan_guardados(self):
        r = repo_inv.crear_rollo("TelaTest", 80, precio_compra=450000, proveedor="Textiles del Sur")
        self.assertEqual(r["precio_compra"], 450000.0)
        self.assertEqual(r["proveedor"], "Textiles del Sur")

    def test_precio_compra_y_proveedor_por_defecto_vacios(self):
        r = repo_inv.crear_rollo("TelaTest", 80)
        self.assertEqual(r["precio_compra"], 0.0)
        self.assertEqual(r["proveedor"], "")

    def test_rollo_nuevo_arranca_activo(self):
        r = repo_inv.crear_rollo("TelaTest", 80)
        self.assertEqual(r["estado"], "activo")

    def test_valor_explicito_se_respeta(self):
        r = repo_inv.crear_rollo("TelaTest", 80, valor=9500)
        self.assertEqual(r["valor"], 9500.0)

    def test_valor_por_defecto_usa_el_del_ultimo_rollo_del_mismo_textil(self):
        repo_inv.crear_rollo("TelaTest", 80, valor=9000)
        repo_inv.crear_rollo("TelaTest", 40, valor=9500)  # el más nuevo
        r3 = repo_inv.crear_rollo("TelaTest", 60)  # sin valor -> hereda del último
        self.assertEqual(r3["valor"], 9500.0)

    def test_valor_por_defecto_sin_rollo_previo_usa_catalogo_de_textiles(self):
        with mock.patch.dict("core.repositorio.TEXTILES_VALORES", {"TelaTest": 11000.0}, clear=True):
            r = repo_inv.crear_rollo("TelaTest", 80)
            self.assertEqual(r["valor"], 11000.0)

    def test_valor_por_defecto_sin_rollo_previo_ni_catalogo_queda_none(self):
        with mock.patch.dict("core.repositorio.TEXTILES_VALORES", {}, clear=True):
            r = repo_inv.crear_rollo("TelaTest", 80)
            self.assertIsNone(r["valor"])

    def test_editar_rollo_actualiza_textil_precio_valor_y_proveedor(self):
        r = repo_inv.crear_rollo("TelaTest", 80)
        editado = repo_inv.editar_rollo(
            r["id"], "Backlight Test",
            precio_compra=300000, valor=12000, proveedor="Proveedor X")
        self.assertEqual(editado["nombre_textil"], "Backlight Test")
        self.assertEqual(repo_inv.ancho_rollo(editado), _ANCHOS["Backlight Test"])
        self.assertEqual(editado["precio_compra"], 300000.0)
        self.assertEqual(editado["valor"], 12000.0)
        self.assertEqual(editado["proveedor"], "Proveedor X")
        self.assertEqual(editado["metros_restantes"], 80.0)  # no lo toca

    def test_cambiar_el_valor_queda_en_el_historial_y_se_puede_deshacer(self):
        r = repo_inv.crear_rollo("TelaTest", 50.0, valor=1000.0)
        editado = repo_inv.editar_rollo(r["id"], "TelaTest", valor=1500.0)
        entrada = editado["usos"][-1]
        self.assertEqual((entrada["tipo"], entrada["valor_anterior"], entrada["valor_nuevo"]), ("precio", 1000.0, 1500.0))
        self.assertEqual(entrada["metros_restantes_anterior"], entrada["metros_restantes_nuevo"])
        restaurado = repo_inv.eliminar_ajuste(r["id"], entrada["id"])
        self.assertEqual(restaurado["valor"], 1000.0)

    def test_editar_sin_cambiar_el_valor_no_deja_entrada(self):
        r = repo_inv.crear_rollo("TelaTest", 50.0, valor=1000.0)
        self.assertEqual(repo_inv.editar_rollo(r["id"], "TelaTest", valor=1000.0)["usos"], [])

    def test_fijar_valor_de_todos_los_rollos_queda_en_el_historial(self):
        r = repo_inv.crear_rollo("TelaTest", 50.0, valor=1000.0)
        self.assertEqual(repo_inv.fijar_valor_rollos("TelaTest", 1200.0), 1)
        self.assertEqual(repo_inv.obtener_rollo(r["id"])["usos"][-1]["valor_nuevo"], 1200.0)

    def test_editar_rollo_inexistente_da_none(self):
        self.assertIsNone(repo_inv.editar_rollo("9999", "X"))

    def test_el_ancho_es_el_del_textil(self):
        # Pedido de Bruno (2026-11-04): no se guarda en el rollo.
        r = repo_inv.crear_rollo("TelaTest", 80)
        self.assertNotIn("ancho", r)
        self.assertEqual(repo_inv.ancho_rollo(r), _ANCHOS["TelaTest"])
        with mock.patch.dict("core.repositorio.TEXTILES_ANCHOS", {"TelaTest": 1.6}):
            self.assertEqual(repo_inv.ancho_rollo(repo_inv.obtener_rollo(r["id"])), 1.6)

    def test_un_textil_fuera_del_catalogo_usa_el_ancho_guardado(self):
        # Los rollos de la planilla que todavía tienen el nombre de allá.
        r = repo_inv.crear_rollo("TelaTest", 80)
        viejo = {**r, "nombre_textil": "LONA RUSTICA", "ancho": 1.44}
        repo_inv._escribir_rollo(repo_inv.carpeta_activos(), viejo)
        self.assertEqual(repo_inv.ancho_rollo(repo_inv.obtener_rollo(r["id"])), 1.44)
        self.assertIsNone(repo_inv.ancho_rollo({**viejo, "ancho": 0.0}))
        # Al pasarlo a un textil del catálogo, el guardado sobra.
        editado = repo_inv.editar_rollo(r["id"], "TelaTest")
        self.assertNotIn("ancho", editado)
        self.assertEqual(repo_inv.ancho_rollo(editado), _ANCHOS["TelaTest"])

    def test_crear_rollo_le_pone_fecha_de_hoy(self):
        r = repo_inv.crear_rollo("TelaTest", 80)
        self.assertEqual(r["fecha"], repo_inv._hoy_dma())

    def test_leer_hace_backfill_de_fecha_para_rollos_viejos(self):
        # Simula un rollo guardado antes de que existiera el campo "fecha"
        # (escribe directo el JSON, sin pasar por crear_rollo).
        repo_inv._escribir_rollo(repo_inv.carpeta_activos(), {
            "id": "0001", "nombre_textil": "TelaTest", "ancho": 1.5,
            "metros_iniciales": 10.0, "metros_restantes": 10.0, "usos": [],
        })
        rollos = repo_inv.listar_rollos()
        self.assertEqual(rollos[0]["fecha"], repo_inv._hoy_dma())
        # El backfill se guarda de verdad, no solo en la lectura en memoria.
        self.assertEqual(repo_inv.obtener_rollo("0001")["fecha"], repo_inv._hoy_dma())

    def test_rollo_viejo_sin_los_campos_nuevos_recibe_defaults_al_leer(self):
        # Simula un rollo guardado antes de precio_compra/valor/proveedor/
        # estado — a diferencia de "fecha", estos defaults NO se inventan
        # (valor queda None, no una adivinanza) y no se persisten solos.
        repo_inv._escribir_rollo(repo_inv.carpeta_activos(), {
            "id": "0002", "nombre_textil": "TelaTest", "ancho": 1.5,
            "metros_iniciales": 10.0, "metros_restantes": 10.0,
            "fecha": "01/01/2026", "usos": [],
        })
        r = repo_inv.obtener_rollo("0002")
        self.assertEqual(r["precio_compra"], 0.0)
        self.assertIsNone(r["valor"])
        self.assertEqual(r["proveedor"], "")
        self.assertEqual(r["estado"], "activo")


class TestCambiarNumeroRollo(_ConRutaTemporalYCatalogo):
    """Editar rollo › Número (pedido de Bruno, 2026-11-26)."""

    def setUp(self):
        super().setUp()
        import core.repositorio_ops as repo_ops
        self._ops = Path(self._tmp.name) / "OPs"
        parche = mock.patch.object(repo_ops, "_ruta_base", lambda: self._ops)
        parche.start()
        self.addCleanup(parche.stop)

    def _op(self, carpeta, numero, id_rollo):
        import json
        ruta = self._ops / carpeta / f"{numero}.json"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps({"OP": numero, "productos": [{"RollosUsados": [{"id": id_rollo, "metros": 3.0}]}]}),
                        encoding="utf-8")
        return ruta

    @staticmethod
    def _rollo_de(ruta):
        import json
        return json.loads(ruta.read_text(encoding="utf-8"))["productos"][0]["RollosUsados"][0]["id"]

    def test_cambia_el_numero_y_el_archivo(self):
        r = repo_inv.crear_rollo("TelaTest", 100)          # 0001
        repo_inv.crear_rollo("TelaTest", 50)               # 0002
        editado = repo_inv.editar_rollo(r["id"], "TelaTest", nuevo_id="40")
        self.assertEqual(editado["id"], "0040")
        self.assertTrue((repo_inv.carpeta_activos() / "0040.json").exists())
        self.assertFalse((repo_inv.carpeta_activos() / "0001.json").exists())
        self.assertIsNone(repo_inv.obtener_rollo("0001"))
        self.assertEqual(repo_inv.obtener_rollo("0040")["metros_restantes"], 100.0)
        u = editado["usos"][-1]
        self.assertEqual((u["tipo"], u["id_anterior"], u["id_nuevo"]), ("numero", "0001", "0040"))
        # El automático: el mayor + 1.
        self.assertEqual(repo_inv.siguiente_id(), "0041")

    def test_el_numero_viejo_queda_libre(self):
        r = repo_inv.crear_rollo("TelaTest", 100, id_="9")
        repo_inv.editar_rollo(r["id"], "TelaTest", nuevo_id="5")
        self.assertEqual(repo_inv.validar_id("9"), ("0009", None))
        self.assertEqual(repo_inv.siguiente_id(), "0006")

    def test_no_deja_repetir_y_no_cambia_nada(self):
        a = repo_inv.crear_rollo("TelaTest", 100)
        b = repo_inv.crear_rollo("TelaTest", 50)
        with self.assertRaises(ValueError):
            repo_inv.editar_rollo(a["id"], "Backlight Test", proveedor="Otro", nuevo_id=b["id"])
        guardado = repo_inv.obtener_rollo(a["id"])
        self.assertEqual((guardado["nombre_textil"], guardado["proveedor"]), ("TelaTest", ""))

    def test_no_deja_usar_el_de_un_decomisionado(self):
        viejo = repo_inv.crear_rollo("TelaTest", 10)
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_inv.decomisionar_rollo(viejo["id"])
        with self.assertRaisesRegex(ValueError, "decomisionado"):
            repo_inv.editar_rollo(r["id"], "TelaTest", nuevo_id=viejo["id"])

    def test_el_mismo_numero_no_es_un_cambio(self):
        r = repo_inv.crear_rollo("TelaTest", 100, id_="0012")
        for mismo in ("12", "0012", "", None):
            editado = repo_inv.editar_rollo(r["id"], "TelaTest", nuevo_id=mismo)
            self.assertEqual(editado["id"], "0012")
        self.assertFalse(any(u["tipo"] == "numero" for u in repo_inv.obtener_rollo("0012")["usos"]))

    def test_las_ops_en_curso_pasan_al_numero_nuevo(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        activa = self._op("JSON", 7001, r["id"])
        pendiente = self._op("Pendiente", 7002, r["id"])
        completada = self._op("Completadas", 7003, r["id"])
        otra = self._op("JSON", 7004, "0099")
        historial = self._op("Historial/2026/11", 7000, r["id"])
        repo_inv.editar_rollo(r["id"], "TelaTest", nuevo_id="77")
        for ruta in (activa, pendiente, completada):
            self.assertEqual(self._rollo_de(ruta), "0077", ruta)
        self.assertEqual(self._rollo_de(otra), "0099")
        self.assertEqual(self._rollo_de(historial), "0001")

    def test_el_cambio_de_numero_no_se_deshace(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        editado = repo_inv.editar_rollo(r["id"], "TelaTest", nuevo_id="3")
        self.assertIsNone(repo_inv.eliminar_ajuste("0003", editado["usos"][-1]["id"]))
        self.assertEqual(repo_inv.obtener_rollo("0003")["usos"][-1]["tipo"], "numero")


class TestDecomisionarRollo(_ConRutaTemporalYCatalogo):

    def test_decomisionar_saca_el_rollo_de_la_lista_activa(self):
        r = repo_inv.crear_rollo("TelaTest", 80)
        self.assertTrue(repo_inv.decomisionar_rollo(r["id"]))
        self.assertIsNone(repo_inv.obtener_rollo(r["id"]))

    def test_decomisionar_inexistente_da_false(self):
        self.assertFalse(repo_inv.decomisionar_rollo("9999"))

    def test_decomisionar_archiva_el_registro_completo_con_fecha_de_decomiso(self):
        r = repo_inv.crear_rollo("TelaTest", 80)
        repo_inv.ajustar_restante(r["id"], 40, "Se usó a mano")
        repo_inv.decomisionar_rollo(r["id"])

        archivos = list(repo_inv.carpeta_decomisionados().rglob("*.json"))
        self.assertEqual(len(archivos), 1)
        archivado = repo_inv._leer_rollo(archivos[0])
        self.assertEqual(archivado["id"], r["id"])
        self.assertEqual(archivado["metros_restantes"], 40.0)
        self.assertEqual(len(archivado["usos"]), 1)   # el historial de ajustes no se pierde
        self.assertEqual(archivado["fecha_decomiso"], repo_inv._hoy_dma())

        hoy = datetime.now()
        ruta_esperada = (repo_inv.carpeta_decomisionados()
                          / f"{hoy.year:04d}" / f"{hoy.month:02d}" / f"{r['id']}.json")
        self.assertEqual(archivos[0], ruta_esperada)

    def test_decomisionar_no_afecta_otros_rollos(self):
        r1 = repo_inv.crear_rollo("TelaTest", 80)
        r2 = repo_inv.crear_rollo("TelaTest", 40)
        repo_inv.decomisionar_rollo(r1["id"])
        self.assertIsNotNone(repo_inv.obtener_rollo(r2["id"]))
        self.assertEqual(len(repo_inv.listar_rollos()), 1)

    def test_id_de_rollo_decomisionado_no_se_reusa(self):
        r1 = repo_inv.crear_rollo("TelaTest", 80)
        repo_inv.decomisionar_rollo(r1["id"])
        r2 = repo_inv.crear_rollo("TelaTest", 40)
        self.assertNotEqual(r2["id"], r1["id"])


class TestAjustarRestante(_ConRutaTemporalYCatalogo):

    def test_ajuste_baja_queda_logueado(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        actualizado = repo_inv.ajustar_restante(r["id"], 60, "Se usaron 40m sin registrar")
        self.assertEqual(actualizado["metros_restantes"], 60.0)
        self.assertEqual(len(actualizado["usos"]), 1)
        entrada = actualizado["usos"][0]
        self.assertEqual(entrada["tipo"], "ajuste")
        self.assertEqual(entrada["metros_restantes_anterior"], 100.0)
        self.assertEqual(entrada["metros_restantes_nuevo"], 60.0)
        self.assertEqual(entrada["descripcion"], "Se usaron 40m sin registrar")

    def test_ajuste_que_supera_iniciales_tambien_sube_iniciales(self):
        r = repo_inv.crear_rollo("TelaTest", 50)
        actualizado = repo_inv.ajustar_restante(r["id"], 80, "Encontramos más stock")
        self.assertEqual(actualizado["metros_restantes"], 80.0)
        self.assertEqual(actualizado["metros_iniciales"], 80.0)

    def test_ajuste_que_no_supera_iniciales_no_lo_toca(self):
        r = repo_inv.crear_rollo("TelaTest", 150)  # iniciales también queda en 150
        actualizado = repo_inv.ajustar_restante(r["id"], 80, "Recuento")
        self.assertEqual(actualizado["metros_iniciales"], 150.0)

    def test_ajuste_de_rollo_inexistente_da_none(self):
        self.assertIsNone(repo_inv.ajustar_restante("9999", 10, "x"))

    def test_eliminar_ajuste_mas_reciente_restaura_valor_anterior(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        actualizado = repo_inv.ajustar_restante(r["id"], 60, "Ajuste 1")
        id_ajuste = actualizado["usos"][-1]["id"]
        restaurado = repo_inv.eliminar_ajuste(r["id"], id_ajuste)
        self.assertEqual(restaurado["metros_restantes"], 100.0)
        self.assertEqual(restaurado["usos"], [])

    def test_eliminar_ajuste_que_no_es_el_mas_reciente_no_hace_nada(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        primero = repo_inv.ajustar_restante(r["id"], 60, "Ajuste 1")
        id_primero = primero["usos"][-1]["id"]
        repo_inv.ajustar_restante(r["id"], 40, "Ajuste 2")

        resultado = repo_inv.eliminar_ajuste(r["id"], id_primero)

        self.assertIsNone(resultado)
        actual = repo_inv.obtener_rollo(r["id"])
        self.assertEqual(actual["metros_restantes"], 40.0)
        self.assertEqual(len(actual["usos"]), 2)

    def test_eliminar_ajuste_de_rollo_inexistente_da_none(self):
        self.assertIsNone(repo_inv.eliminar_ajuste("9999", "loquesea"))


class TestMetrosNecesariosYFaltantes(_ConRutaTemporalYCatalogo):

    def test_producto_estandar_metros_es_ml_directo(self):
        # ancho tela = ancho producto = 1.5 -> UxA=1, ratio=1, ml=alto=10
        # + 1 de MARGEN_TENSION_ML (ver core.repositorio_inventario) = 11
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)
        necesarios = repo_inv.metros_necesarios([p])
        self.assertAlmostEqual(necesarios["TelaTest"], 11.0)

    def test_producto_backlight_convierte_area_a_metros_lineales(self):
        # área = 2*2*60 = 240 m²; ancho catálogo 1.48 -> 240/1.48 metros
        # lineales + 1 de MARGEN_TENSION_ML
        p = _producto_backlight(ancho=2.0, alto=2.0, cantidad=60)
        necesarios = repo_inv.metros_necesarios([p])
        self.assertAlmostEqual(necesarios["Backlight Test"], 240 / 1.48 + 1.0, places=2)

    def test_agrupa_por_textil_sumando_varios_productos(self):
        # 5+1 (margen) + 3+1 (margen) = 10 — el margen es POR PRODUCTO, no
        # una vez por textil (ver MARGEN_TENSION_ML).
        p1 = _producto_estandar(ancho=1.5, alto=5.0, cantidad=1)
        p2 = _producto_estandar(ancho=1.5, alto=3.0, cantidad=1)
        necesarios = repo_inv.metros_necesarios([p1, p2])
        self.assertAlmostEqual(necesarios["TelaTest"], 10.0)

    def test_producto_sin_textil_no_cuenta(self):
        p = _producto_estandar(textil="", ancho=1.5, alto=10.0, cantidad=1)
        self.assertEqual(repo_inv.metros_necesarios([p]), {})

    def test_calcular_faltantes_vacio_con_stock_suficiente(self):
        # Necesita 10 + 1 de margen = 11; 100 alcanza de sobra.
        repo_inv.crear_rollo("TelaTest", 100)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)
        self.assertEqual(repo_inv.calcular_faltantes([p]), [])

    def test_calcular_faltantes_reporta_textil_corto(self):
        # Necesita 10 + 1 de margen = 11; hay 5 (un solo rollo, no alcanza
        # ni él solo ni sumado) -> el producto entero queda sin cubrir, así
        # que "faltante" es el necesario completo (11), no la diferencia
        # aritmética 11-5=6 — desde que un producto no se reparte entre
        # rollos (pedido de Bruno, 2026-09-15), "faltante" es "cuánto de lo
        # necesario quedó sin ningún rollo que lo cubra solo", no un simple
        # necesario-disponible.
        repo_inv.crear_rollo("TelaTest", 5)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)
        faltantes = repo_inv.calcular_faltantes([p])
        self.assertEqual(len(faltantes), 1)
        self.assertEqual(faltantes[0]["textil"], "TelaTest")
        self.assertAlmostEqual(faltantes[0]["necesario"], 11.0)
        self.assertAlmostEqual(faltantes[0]["disponible"], 5.0)
        self.assertAlmostEqual(faltantes[0]["faltante"], 11.0)

    def test_calcular_faltantes_sin_stock_de_ese_textil(self):
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)
        faltantes = repo_inv.calcular_faltantes([p])
        self.assertEqual(faltantes[0]["disponible"], 0.0)

    def test_calcular_faltantes_no_alcanza_si_ningun_rollo_solo_cubre(self):
        # 6+6=12 alcanzaría SUMADO, pero ningún rollo por sí solo llega a
        # los 11 que hacen falta (10 + 1 de margen) — desde que un
        # producto no se reparte entre rollos (pedido de Bruno,
        # 2026-09-15), esto SÍ es un faltante real, aunque la suma total
        # diga que "hay tela de sobra".
        repo_inv.crear_rollo("TelaTest", 6)
        repo_inv.crear_rollo("TelaTest", 6)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)  # necesita 10+1
        faltantes = repo_inv.calcular_faltantes([p])
        self.assertEqual(len(faltantes), 1)
        self.assertEqual(faltantes[0]["textil"], "TelaTest")
        self.assertAlmostEqual(faltantes[0]["necesario"], 11.0)
        self.assertAlmostEqual(faltantes[0]["disponible"], 12.0)
        self.assertAlmostEqual(faltantes[0]["faltante"], 11.0)

    def test_calcular_faltantes_dos_productos_mismo_textil_uno_no_alcanza(self):
        # Rollo único de 15m: el primer producto (necesita 11) se lo lleva
        # entero en la simulación (quedarían 4), el segundo (necesita 6) ya
        # no tiene ningún rollo que le alcance solo -> el faltante
        # reportado es el del segundo (6), no el primero ni la resta 11-4.
        repo_inv.crear_rollo("TelaTest", 15)
        p1 = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)  # necesita 11
        p2 = _producto_estandar(ancho=1.5, alto=5.0, cantidad=1)   # necesita 6
        faltantes = repo_inv.calcular_faltantes([p1, p2])
        self.assertEqual(len(faltantes), 1)
        self.assertAlmostEqual(faltantes[0]["faltante"], 6.0)


class TestConsumirParaOp(_ConRutaTemporalYCatalogo):

    def test_consume_de_un_solo_rollo_si_alcanza(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)  # necesita 10+1 (margen)
        asignaciones = repo_inv.consumir_para_op([p], 4210, "Cliente ABC")

        actualizado = repo_inv.obtener_rollo(r["id"])
        self.assertEqual(actualizado["metros_restantes"], 89.0)
        self.assertEqual(len(actualizado["usos"]), 1)
        entrada = actualizado["usos"][0]
        self.assertEqual(entrada["tipo"], "consumo")
        self.assertIn("4210", entrada["descripcion"])
        self.assertIn("Cliente ABC", entrada["descripcion"])

        # El retorno es lo que ui/dialogo_aprobar.py graba como
        # producto["RollosUsados"] — el panel de producción lo lee tal cual.
        self.assertEqual(asignaciones, [[{"id": r["id"], "metros": 11.0}]])

    def test_consumo_guarda_el_valor_por_metro_del_momento(self):
        r = repo_inv.crear_rollo("TelaTest", 100, valor=8000.0)
        repo_inv.consumir_para_op([_producto_estandar()], 4210, "Cliente ABC")
        self.assertEqual(repo_inv.obtener_rollo(r["id"])["usos"][0]["valor_venta"], 8000.0)

    def test_revertir_devuelve_los_metros_y_deja_el_consumo_marcado(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_inv.consumir_para_op([_producto_estandar()], 4210)   # 11 m
        fechas = repo_inv.revertir_consumo_op(4210)
        rollo = repo_inv.obtener_rollo(r["id"])
        self.assertEqual(len(fechas), 1)
        self.assertEqual(rollo["metros_restantes"], 100.0)
        consumo = rollo["usos"][0]
        self.assertEqual((consumo["metros_revertidos"], consumo["metros_restantes_nuevo"]), (11.0, 100.0))
        self.assertTrue(consumo["revertido"])

    def test_revertir_corre_las_entradas_posteriores(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_inv.consumir_para_op([_producto_estandar()], 4210)   # 100 → 89
        repo_inv.ajustar_restante(r["id"], 80.0)                   # 89 → 80
        repo_inv.revertir_consumo_op(4210)
        rollo = repo_inv.obtener_rollo(r["id"])
        ajuste = rollo["usos"][-1]
        self.assertEqual((ajuste["metros_restantes_anterior"], ajuste["metros_restantes_nuevo"]), (100.0, 91.0))
        self.assertEqual(rollo["metros_restantes"], 91.0)

    def test_revertir_no_toca_otras_ops_ni_revierte_dos_veces(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_inv.consumir_para_op([_producto_estandar()], 4210)
        repo_inv.consumir_para_op([_producto_estandar()], 4211)
        repo_inv.revertir_consumo_op(4210)
        self.assertEqual(repo_inv.revertir_consumo_op(4210), [])
        self.assertEqual(repo_inv.obtener_rollo(r["id"])["metros_restantes"], 89.0)

    def test_revertir_alcanza_a_un_rollo_decomisionado(self):
        r = repo_inv.crear_rollo("TelaTest", 11)
        repo_inv.consumir_para_op([_producto_estandar()], 4210)   # lo deja en 0
        repo_inv.decomisionar_rollo(r["id"])
        repo_inv.revertir_consumo_op(4210)
        decomisionado = repo_inv.listar_decomisionados()[0]
        self.assertEqual(decomisionado["metros_restantes"], 11.0)

    def test_consumo_guarda_numero_op_cliente_tema_y_obs(self):
        # Pedido de Bruno (2026-09-04, pantalla ver-rollo.html): cada
        # consumo tiene que poder mostrar de qué OP/cliente/tema salió,
        # sin depender de ir a buscar la OP después (puede haberse movido
        # de carpeta o borrado).
        r = repo_inv.crear_rollo("TelaTest", 100)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)
        p["tema"] = "Logo azul"
        p["obs"] = "Ojales cada 50cm"

        repo_inv.consumir_para_op([p], 4210, "Cliente ABC")

        entrada = repo_inv.obtener_rollo(r["id"])["usos"][0]
        self.assertEqual(entrada["numero_op"], 4210)
        self.assertEqual(entrada["cliente"], "Cliente ABC")
        self.assertEqual(entrada["tema"], "Logo azul")
        self.assertEqual(entrada["obs"], "Ojales cada 50cm")

    def test_ajuste_no_guarda_campos_de_consumo(self):
        # numero_op/cliente/tema/obs son propios de "consumo" — un ajuste
        # manual no tiene ninguno de los dos, así que no deberían aparecer.
        r = repo_inv.crear_rollo("TelaTest", 100)
        actualizado = repo_inv.ajustar_restante(r["id"], 80, "Recuento")
        entrada = actualizado["usos"][0]
        self.assertNotIn("numero_op", entrada)
        self.assertNotIn("cliente", entrada)
        self.assertNotIn("tema", entrada)
        self.assertNotIn("obs", entrada)

    def test_un_rollo_justo_al_ml_real_no_alcanza_por_el_margen_de_tension(self):
        # Pedido de Bruno (2026-09-03): un rollo de exactamente 7 m NO puede
        # cubrir un producto que necesita 7 ML reales — hacen falta 8 (7 +
        # MARGEN_TENSION_ML) para que la máquina mantenga la tensión. Y
        # desde 2026-09-15 un producto no se reparte entre rollos, así que
        # el de 7m queda directo afuera de los candidatos (no alcanza
        # solo) — el que sí alcanza solo (8m) es el elegido, intacto el
        # otro.
        r_justo = repo_inv.crear_rollo("TelaTest", 7)
        r_con_margen = repo_inv.crear_rollo("TelaTest", 8)
        p = _producto_estandar(ancho=1.5, alto=7.0, cantidad=1)  # necesita 7+1=8

        asignaciones = repo_inv.consumir_para_op([p], 4210)

        self.assertEqual(repo_inv.obtener_rollo(r_justo["id"])["metros_restantes"], 7.0)  # intacto
        self.assertEqual(repo_inv.obtener_rollo(r_con_margen["id"])["metros_restantes"], 0.0)
        self.assertEqual(asignaciones, [[{"id": r_con_margen["id"], "metros": 8.0}]])

    def test_prioriza_el_rollo_con_menos_metros_restantes_no_el_mas_viejo(self):
        # r1 (0001, "más viejo") tiene MÁS tela que r2 (0002, más nuevo) —
        # el consumo tiene que ir al que tiene MENOS, sin importar el ID.
        r1 = repo_inv.crear_rollo("TelaTest", 100)
        r2 = repo_inv.crear_rollo("TelaTest", 6)
        p = _producto_estandar(ancho=1.5, alto=4.0, cantidad=1)  # necesita 4+1=5, r2 alcanza solo

        asignaciones = repo_inv.consumir_para_op([p], 4210)

        self.assertEqual(repo_inv.obtener_rollo(r1["id"])["metros_restantes"], 100.0)  # intacto
        self.assertEqual(repo_inv.obtener_rollo(r2["id"])["metros_restantes"], 1.0)
        self.assertEqual(asignaciones, [[{"id": r2["id"], "metros": 5.0}]])

    def test_un_producto_nunca_se_reparte_entre_varios_rollos(self):
        # Pedido de Bruno (2026-09-15): partir un producto entre dos rollos
        # gastaría MARGEN_TENSION_ML dos veces (una carga de máquina por
        # rollo distinto) — así que el rollo chico que no alcanza SOLO
        # queda afuera de los candidatos, aunque sumado al grande sí
        # cubriría los 11 que hacen falta.
        r_chico = repo_inv.crear_rollo("TelaTest", 3)
        r_grande = repo_inv.crear_rollo("TelaTest", 100)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)  # necesita 10+1=11

        asignaciones = repo_inv.consumir_para_op([p], 4210)

        self.assertEqual(repo_inv.obtener_rollo(r_chico["id"])["metros_restantes"], 3.0)  # intacto
        self.assertEqual(repo_inv.obtener_rollo(r_grande["id"])["metros_restantes"], 89.0)
        self.assertEqual(asignaciones, [[{"id": r_grande["id"], "metros": 11.0}]])

    def test_producto_queda_sin_rollo_si_ninguno_solo_alcanza(self):
        # Ni r1 ni r2 llegan solos a los 11 que hacen falta, aunque 6+6=12
        # los cubriría sumados — como no se reparten, el producto queda sin
        # asignación (en la práctica calcular_faltantes ya debería haber
        # bloqueado la aprobación antes de llegar acá, pero esta función
        # no revienta si de todos modos pasa).
        r1 = repo_inv.crear_rollo("TelaTest", 6)
        r2 = repo_inv.crear_rollo("TelaTest", 6)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)  # necesita 10+1=11

        asignaciones = repo_inv.consumir_para_op([p], 4210)

        self.assertEqual(asignaciones, [[]])
        self.assertEqual(repo_inv.obtener_rollo(r1["id"])["metros_restantes"], 6.0)
        self.assertEqual(repo_inv.obtener_rollo(r2["id"])["metros_restantes"], 6.0)

    def test_dos_productos_mismo_textil_pueden_terminar_en_rollos_distintos(self):
        # Rollo chico (6m) alcanza solo para el primer producto (5); el
        # segundo (necesita 8) ya no cabe en lo que le queda al chico (1m)
        # así que le toca el grande — DOS rollos distintos tocados en la
        # misma OP, uno por producto, ninguno partido.
        r_chico = repo_inv.crear_rollo("TelaTest", 6)
        r_grande = repo_inv.crear_rollo("TelaTest", 100)
        p1 = _producto_estandar(ancho=1.5, alto=4.0, cantidad=1)  # necesita 4+1=5
        p2 = _producto_estandar(ancho=1.5, alto=7.0, cantidad=1)  # necesita 7+1=8

        asignaciones = repo_inv.consumir_para_op([p1, p2], 4210)

        self.assertEqual(asignaciones, [
            [{"id": r_chico["id"], "metros": 5.0}],
            [{"id": r_grande["id"], "metros": 8.0}],
        ])
        self.assertEqual(repo_inv.obtener_rollo(r_chico["id"])["metros_restantes"], 1.0)
        self.assertEqual(repo_inv.obtener_rollo(r_grande["id"])["metros_restantes"], 92.0)

    def test_dos_productos_del_mismo_textil_no_pisan_el_stock_entre_si(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        p1 = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)  # necesita 10+1=11
        p2 = _producto_estandar(ancho=1.5, alto=5.0, cantidad=1)   # necesita 5+1=6

        asignaciones = repo_inv.consumir_para_op([p1, p2], 4210)

        self.assertEqual(repo_inv.obtener_rollo(r["id"])["metros_restantes"], 83.0)
        # RollosUsados (lo que lee el panel de TV) sigue siendo POR
        # PRODUCTO — cada tarjeta necesita su propio metraje.
        self.assertEqual(asignaciones, [
            [{"id": r["id"], "metros": 11.0}],
            [{"id": r["id"], "metros": 6.0}],
        ])
        # Pero el historial del ROLLO queda con UN SOLO registro de
        # consumo por OP (pedido de Bruno, 2026-09-16), no uno por
        # producto — aunque dos productos distintos lo hayan tocado.
        usos = repo_inv.obtener_rollo(r["id"])["usos"]
        self.assertEqual(len(usos), 1)
        self.assertEqual(usos[0]["metros_restantes_anterior"], 100.0)
        self.assertEqual(usos[0]["metros_restantes_nuevo"], 83.0)

    def test_registro_combinado_une_temas_y_obs_de_los_productos_sin_repetir(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        p1 = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)
        p1["tema"] = "Logo azul"
        p1["obs"] = "Ojales cada 50cm"
        p2 = _producto_estandar(ancho=1.5, alto=5.0, cantidad=1)
        p2["tema"] = "Logo azul"   # mismo tema que p1 — no debe duplicarse
        p2["obs"] = "Sin ojales"
        p3 = _producto_estandar(ancho=1.5, alto=2.0, cantidad=1)
        p3["tema"] = ""            # sin tema — no debe dejar un "; " colgando
        p3["obs"] = ""

        repo_inv.consumir_para_op([p1, p2, p3], 4210, "Cliente ABC")

        entrada = repo_inv.obtener_rollo(r["id"])["usos"][0]
        self.assertEqual(entrada["tema"], "Logo azul")
        self.assertEqual(entrada["obs"], "Ojales cada 50cm; Sin ojales")
        self.assertIn("4210", entrada["descripcion"])
        self.assertIn("Cliente ABC", entrada["descripcion"])

    def test_productos_de_distinto_textil_no_se_agrupan(self):
        r1 = repo_inv.crear_rollo("TelaTest", 100)
        r2 = repo_inv.crear_rollo("Backlight Test", 100)
        p1 = _producto_estandar(textil="TelaTest", ancho=1.5, alto=10.0, cantidad=1)   # necesita 11
        p2 = _producto_backlight(tela="Backlight Test", ancho=1.0, alto=1.0, cantidad=1)

        repo_inv.consumir_para_op([p1, p2], 4210)

        self.assertEqual(len(repo_inv.obtener_rollo(r1["id"])["usos"]), 1)
        self.assertEqual(len(repo_inv.obtener_rollo(r2["id"])["usos"]), 1)

    def test_producto_sin_textil_da_lista_vacia_para_ese_indice(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        p_vacio = _producto_estandar(textil="", ancho=1.5, alto=10.0, cantidad=1)
        p_real = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)  # necesita 10+1=11

        asignaciones = repo_inv.consumir_para_op([p_vacio, p_real], 4210)

        self.assertEqual(asignaciones[0], [])
        self.assertEqual(asignaciones[1], [{"id": r["id"], "metros": 11.0}])

    def test_sin_productos_no_toca_nada(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        asignaciones = repo_inv.consumir_para_op([], 4210)
        self.assertEqual(asignaciones, [])
        self.assertEqual(repo_inv.obtener_rollo(r["id"])["metros_restantes"], 100.0)

    def test_rollo_inactivo_no_se_puede_consumir(self):
        # Aunque sea el único rollo del textil y le sobre tela, un rollo
        # "inactivo" (ver cambiar_estado_rollo) queda afuera del reparto —
        # el producto se queda sin cubrir, como si no hubiera stock.
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_inv.cambiar_estado_rollo(r["id"], activo=False)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)  # necesita 10+1=11

        asignaciones = repo_inv.consumir_para_op([p], 4210)

        self.assertEqual(asignaciones, [[]])
        self.assertEqual(repo_inv.obtener_rollo(r["id"])["metros_restantes"], 100.0)  # intacto


class TestDividirEntreRollos(_ConRutaTemporalYCatalogo):
    """Un producto al que ningún rollo le alcanza solo puede repartir sus
    unidades entre varios, si el usuario lo acepta al aprobar (pedido de
    Bruno, 2026-12-22). Cada pieza sale entera de un rollo, y cada rollo
    suma su metro de margen."""

    def test_sin_dividir_sigue_siendo_un_faltante(self):
        repo_inv.crear_rollo("TelaTest", 55)
        repo_inv.crear_rollo("TelaTest", 55)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=9)   # 90 + 1 = 91
        self.assertEqual(len(repo_inv.calcular_faltantes([p])), 1)

    def test_el_ejemplo_de_bruno_dos_rollos_de_55_y_piezas_de_10(self):
        # En el primero caben 5 piezas (50 + 1 de margen); sus 4 m que
        # sobran no se mezclan con el otro. Las 4 restantes van al segundo.
        a = repo_inv.crear_rollo("TelaTest", 55)
        b = repo_inv.crear_rollo("TelaTest", 55)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=9)
        self.assertEqual(repo_inv.calcular_faltantes([p], dividir=True), [])
        division = repo_inv.division_propuesta([p])
        self.assertEqual(len(division), 1)
        partes = division[0]["partes"]
        self.assertEqual([pt["unidades"] for pt in partes], [5, 4])
        self.assertEqual([pt["metros"] for pt in partes], [51.0, 41.0])
        self.assertEqual({pt["id"] for pt in partes}, {a["id"], b["id"]})

    def test_empieza_por_el_mas_grande_y_termina_en_el_mas_chico_que_alcance(self):
        chico = repo_inv.crear_rollo("TelaTest", 15)
        grande = repo_inv.crear_rollo("TelaTest", 22)
        repo_inv.crear_rollo("TelaTest", 30)          # alcanza para lo que queda, pero sobra más
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=5)   # 51: ninguno solo
        partes = repo_inv.division_propuesta([p])[0]["partes"]
        self.assertEqual(partes[0]["unidades"], 2)    # el de 30: 2 piezas (21 m)
        # Quedan 3 piezas (31 m): ninguno alcanza; el de 22 lleva 2 (21 m), y
        # la última (11 m) va al más chico que alcanza, el de 15.
        self.assertEqual([(pt["id"], pt["unidades"]) for pt in partes[1:]],
                         [(grande["id"], 2), (chico["id"], 1)])

    def test_si_ni_dividiendo_alcanza_es_faltante_y_no_hay_propuesta(self):
        repo_inv.crear_rollo("TelaTest", 15)
        repo_inv.crear_rollo("TelaTest", 15)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=3)   # 1 pieza por rollo
        self.assertEqual(len(repo_inv.calcular_faltantes([p], dividir=True)), 1)
        self.assertEqual(repo_inv.division_propuesta([p]), [])

    def test_una_sola_pieza_nunca_se_divide(self):
        repo_inv.crear_rollo("TelaTest", 6)
        repo_inv.crear_rollo("TelaTest", 6)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)
        self.assertEqual(len(repo_inv.calcular_faltantes([p], dividir=True)), 1)

    def test_si_un_rollo_alcanza_solo_no_hay_nada_que_dividir(self):
        repo_inv.crear_rollo("TelaTest", 100)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=9)
        self.assertEqual(repo_inv.division_propuesta([p]), [])

    def test_consumir_dividiendo_descuenta_de_cada_rollo_y_reparte_lo_cobrado(self):
        a = repo_inv.crear_rollo("TelaTest", 55)
        b = repo_inv.crear_rollo("TelaTest", 55)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=9)
        cobro = {"textil": {k: 91000.0 for k in ("sin_iva", "con_iva", "sin_iva_sin_desc", "con_iva_sin_desc")}}
        usados = repo_inv.consumir_para_op([p], 4300, "Cliente", cobros=[cobro], dividir=True)[0]
        self.assertEqual([(u["unidades"], u["metros"]) for u in usados], [(5, 51.0), (4, 41.0)])
        restantes = {repo_inv.obtener_rollo(a["id"])["metros_restantes"],
                     repo_inv.obtener_rollo(b["id"])["metros_restantes"]}
        self.assertEqual(restantes, {4.0, 14.0})
        cobrados = sorted(repo_inv.obtener_rollo(u["id"])["usos"][-1]["cobrado"]["sin_iva"] for u in usados)
        # Por los metros de cada rollo (41 y 51 de 92, con los dos márgenes),
        # y entre los dos suman lo cobrado.
        self.assertEqual(cobrados, [round(91000 * 41 / 92, 2), round(91000 * 51 / 92, 2)])
        self.assertAlmostEqual(sum(cobrados), 91000.0, places=1)

    def test_recotizar_devuelve_la_tela_a_los_dos_rollos(self):
        a = repo_inv.crear_rollo("TelaTest", 55)
        b = repo_inv.crear_rollo("TelaTest", 55)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=9)
        repo_inv.consumir_para_op([p], 4301, "Cliente", dividir=True)
        repo_inv.revertir_consumo_op(4301)
        self.assertEqual(repo_inv.obtener_rollo(a["id"])["metros_restantes"], 55.0)
        self.assertEqual(repo_inv.obtener_rollo(b["id"])["metros_restantes"], 55.0)


class TestStockPorTextil(_ConRutaTemporalYCatalogo):

    def test_suma_por_textil(self):
        repo_inv.crear_rollo("TelaTest", 10)
        repo_inv.crear_rollo("TelaTest", 5)
        repo_inv.crear_rollo("Backlight Test", 20)
        stock = repo_inv.stock_por_textil()
        self.assertEqual(stock["TelaTest"], 15.0)
        self.assertEqual(stock["Backlight Test"], 20.0)

    def test_rollo_inactivo_no_cuenta_para_el_stock(self):
        r = repo_inv.crear_rollo("TelaTest", 10)
        repo_inv.crear_rollo("TelaTest", 5)
        repo_inv.cambiar_estado_rollo(r["id"], activo=False)
        stock = repo_inv.stock_por_textil()
        self.assertEqual(stock["TelaTest"], 5.0)


class TestAvisosStock(_ConRutaTemporalYCatalogo):

    def test_rollo_activo_con_suficiente_stock_no_genera_aviso(self):
        repo_inv.crear_rollo("TelaTest", 30)
        self.assertEqual(repo_inv.avisos_stock(minimo=25), [])

    def test_sin_ningun_rollo_del_textil_no_genera_aviso(self):
        # Ver docstring de avisos_stock: un textil que nunca se cargó como
        # rollo queda fuera del chequeo a propósito.
        self.assertEqual(repo_inv.avisos_stock(minimo=25), [])

    def test_solo_inactivo_con_suficiente_stock_da_amarilla(self):
        r = repo_inv.crear_rollo("TelaTest", 30)
        repo_inv.cambiar_estado_rollo(r["id"], activo=False)
        avisos = repo_inv.avisos_stock(minimo=25)
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0], {"textil": "TelaTest", "severidad": "amarilla", "metros": 30.0})

    def test_ningun_rollo_individual_alcanza_pero_la_suma_si_da_naranja(self):
        repo_inv.crear_rollo("TelaTest", 15)
        repo_inv.crear_rollo("TelaTest", 15)
        avisos = repo_inv.avisos_stock(minimo=25)
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0], {"textil": "TelaTest", "severidad": "naranja", "metros": 30.0})

    def test_ni_sumando_todo_alcanza_da_roja(self):
        repo_inv.crear_rollo("TelaTest", 10)
        repo_inv.crear_rollo("TelaTest", 5)
        avisos = repo_inv.avisos_stock(minimo=25)
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0], {"textil": "TelaTest", "severidad": "roja", "metros": 15.0})

    def test_sin_ningun_rollo_del_textil_es_roja_si_hay_otros_rollos(self):
        # Mismo caso que arriba, pero mezclado con un rollo de otro textil
        # sin problemas — confirma que se agrupa por textil de verdad.
        repo_inv.crear_rollo("TelaTest", 5)
        repo_inv.crear_rollo("Backlight Test", 100)
        avisos = repo_inv.avisos_stock(minimo=25)
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0]["textil"], "TelaTest")

    def test_un_activo_grande_tapa_varios_chicos_del_mismo_textil(self):
        repo_inv.crear_rollo("TelaTest", 3)
        repo_inv.crear_rollo("TelaTest", 40)
        self.assertEqual(repo_inv.avisos_stock(minimo=25), [])

    def test_activo_chico_e_inactivo_grande_da_amarilla_no_naranja(self):
        # El activo chico solo no alcanza, pero como hay un INACTIVO que sí
        # alcanza por sí solo, el aviso tiene que ser amarilla (reactivar
        # alcanza) y no naranja (que implicaría que ningún rollo individual
        # alcanza).
        repo_inv.crear_rollo("TelaTest", 5)
        r2 = repo_inv.crear_rollo("TelaTest", 30)
        repo_inv.cambiar_estado_rollo(r2["id"], activo=False)
        avisos = repo_inv.avisos_stock(minimo=25)
        self.assertEqual(avisos[0]["severidad"], "amarilla")

    def test_decomisionado_no_cuenta_para_nada(self):
        r = repo_inv.crear_rollo("TelaTest", 50)
        repo_inv.decomisionar_rollo(r["id"])
        self.assertEqual(repo_inv.avisos_stock(minimo=25), [])

    def test_agrupa_varios_textiles_con_distinta_gravedad(self):
        repo_inv.crear_rollo("TelaTest", 30)              # sin aviso
        r_amarillo = repo_inv.crear_rollo("Backlight Test", 30)
        repo_inv.cambiar_estado_rollo(r_amarillo["id"], activo=False)
        avisos = repo_inv.avisos_stock(minimo=25)
        self.assertEqual(len(avisos), 1)
        self.assertEqual(avisos[0]["textil"], "Backlight Test")

    def test_recibe_lista_de_rollos_ya_cargada_sin_releer_disco(self):
        rollos = [
            {"nombre_textil": "TelaTest", "estado": "activo", "metros_restantes": 5.0},
        ]
        avisos = repo_inv.avisos_stock(rollos=rollos, minimo=25)
        self.assertEqual(avisos, [{"textil": "TelaTest", "severidad": "roja", "metros": 5.0}])

    def test_minimo_none_usa_core_config_stock_minimo_ml(self):
        repo_inv.crear_rollo("TelaTest", 10)
        with mock.patch.object(repo_inv._config, "STOCK_MINIMO_ML", 5):
            self.assertEqual(repo_inv.avisos_stock(), [])
        with mock.patch.object(repo_inv._config, "STOCK_MINIMO_ML", 20):
            avisos = repo_inv.avisos_stock()
            self.assertEqual(avisos[0]["severidad"], "roja")


class TestCambiarEstadoRollo(_ConRutaTemporalYCatalogo):

    def test_inactivar_y_reactivar(self):
        r = repo_inv.crear_rollo("TelaTest", 80)
        inactivado = repo_inv.cambiar_estado_rollo(r["id"], activo=False)
        self.assertEqual(inactivado["estado"], "inactivo")
        reactivado = repo_inv.cambiar_estado_rollo(r["id"], activo=True)
        self.assertEqual(reactivado["estado"], "activo")

    def test_rollo_inexistente_da_none(self):
        self.assertIsNone(repo_inv.cambiar_estado_rollo("9999", activo=False))

    def test_rollo_inactivo_sigue_apareciendo_en_listar_rollos(self):
        # Estado inactivo NO lo saca de la tabla — solo del cálculo de
        # stock/consumo (ver test_rollo_inactivo_no_cuenta_para_el_stock y
        # TestConsumirParaOp.test_rollo_inactivo_no_se_puede_consumir).
        r = repo_inv.crear_rollo("TelaTest", 80)
        repo_inv.cambiar_estado_rollo(r["id"], activo=False)
        ids = [x["id"] for x in repo_inv.listar_rollos()]
        self.assertIn(r["id"], ids)

    def test_rollo_inactivo_hace_que_calcular_faltantes_lo_ignore(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_inv.cambiar_estado_rollo(r["id"], activo=False)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)  # necesita 10+1=11
        faltantes = repo_inv.calcular_faltantes([p])
        self.assertEqual(len(faltantes), 1)
        self.assertEqual(faltantes[0]["disponible"], 0.0)


class TestAjustarEstado(_ConRutaTemporalYCatalogo):

    def test_desactivar_cambia_estado_y_queda_logueado(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        actualizado = repo_inv.ajustar_estado(r["id"], activo=False, descripcion="Tela reservada")
        self.assertEqual(actualizado["estado"], "inactivo")
        self.assertEqual(len(actualizado["usos"]), 1)
        entrada = actualizado["usos"][0]
        self.assertEqual(entrada["tipo"], "activacion")
        self.assertEqual(entrada["estado_nuevo"], "inactivo")
        self.assertEqual(entrada["descripcion"], "Tela reservada")
        # metros_restantes no cambia con este tipo de ajuste.
        self.assertEqual(entrada["metros_restantes_anterior"], 100.0)
        self.assertEqual(entrada["metros_restantes_nuevo"], 100.0)
        self.assertEqual(actualizado["metros_restantes"], 100.0)

    def test_reactivar_cambia_estado_y_queda_logueado(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_inv.ajustar_estado(r["id"], activo=False)
        actualizado = repo_inv.ajustar_estado(r["id"], activo=True, descripcion="Ya se puede usar")
        self.assertEqual(actualizado["estado"], "activo")
        self.assertEqual(actualizado["usos"][-1]["estado_nuevo"], "activo")

    def test_no_guarda_campos_de_consumo(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        actualizado = repo_inv.ajustar_estado(r["id"], activo=False, descripcion="x")
        entrada = actualizado["usos"][0]
        self.assertNotIn("numero_op", entrada)
        self.assertNotIn("cliente", entrada)
        self.assertNotIn("tema", entrada)
        self.assertNotIn("obs", entrada)

    def test_ajuste_de_cantidad_no_guarda_estado_nuevo(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        actualizado = repo_inv.ajustar_restante(r["id"], 60, "Recuento")
        self.assertNotIn("estado_nuevo", actualizado["usos"][0])

    def test_rollo_inexistente_da_none(self):
        self.assertIsNone(repo_inv.ajustar_estado("9999", activo=False))

    def test_deshacer_activacion_mas_reciente_restaura_estado_anterior(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        actualizado = repo_inv.ajustar_estado(r["id"], activo=False, descripcion="Reservada")
        id_activacion = actualizado["usos"][-1]["id"]

        restaurado = repo_inv.eliminar_ajuste(r["id"], id_activacion)

        self.assertEqual(restaurado["estado"], "activo")
        self.assertEqual(restaurado["usos"], [])

    def test_deshacer_reactivacion_mas_reciente_vuelve_a_inactivo(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        repo_inv.ajustar_estado(r["id"], activo=False)
        reactivado = repo_inv.ajustar_estado(r["id"], activo=True)
        id_reactivacion = reactivado["usos"][-1]["id"]

        restaurado = repo_inv.eliminar_ajuste(r["id"], id_reactivacion)

        self.assertEqual(restaurado["estado"], "inactivo")


class TestMigrarFormatoViejo(_ConRutaTemporalYCatalogo):
    """Migración de rollos_tela.json/rollos_tela_historial.json (formato
    de antes, una lista JSON única) al formato actual (un archivo por
    rollo). No usa _ConRutaTemporalYCatalogo.setUp para ROLLOS_PATH_VIEJO/
    HISTORIAL_PATH_VIEJO — esos se mockean acá, por test, para no
    depender de _CONF_DIR real."""

    def setUp(self):
        super().setUp()
        self._viejo_rollos = Path(self._tmp.name) / "rollos_tela.json"
        self._viejo_historial = Path(self._tmp.name) / "rollos_tela_historial.json"
        self._parche_viejo_rollos = mock.patch.object(repo_inv, "ROLLOS_PATH_VIEJO", self._viejo_rollos)
        self._parche_viejo_rollos.start()
        self.addCleanup(self._parche_viejo_rollos.stop)
        self._parche_viejo_historial = mock.patch.object(repo_inv, "HISTORIAL_PATH_VIEJO", self._viejo_historial)
        self._parche_viejo_historial.start()
        self.addCleanup(self._parche_viejo_historial.stop)

    def test_migra_rollos_activos_a_un_archivo_por_rollo(self):
        self._viejo_rollos.write_text(
            '[{"id": "0001", "nombre_textil": "TelaTest", "ancho": 1.5, '
            '"metros_iniciales": 10.0, "metros_restantes": 10.0, "fecha": "01/01/2026", "usos": []}]',
            encoding="utf-8",
        )
        repo_inv.migrar_formato_viejo()

        rollo = repo_inv.obtener_rollo("0001")
        self.assertIsNotNone(rollo)
        self.assertEqual(rollo["nombre_textil"], "TelaTest")
        self.assertFalse(self._viejo_rollos.exists())
        self.assertTrue(self._viejo_rollos.with_name("rollos_tela.json.migrado").exists())

    def test_migra_historial_a_decomisionados_por_mes(self):
        self._viejo_historial.write_text(
            '[{"id": "0002", "nombre_textil": "TelaTest", "ancho": 1.5, '
            '"metros_iniciales": 10.0, "metros_restantes": 0.0, "fecha": "01/01/2026", '
            '"usos": [], "fecha_decomiso": "15/03/2026"}]',
            encoding="utf-8",
        )
        repo_inv.migrar_formato_viejo()

        destino = repo_inv.carpeta_decomisionados() / "2026" / "03" / "0002.json"
        self.assertTrue(destino.exists())
        self.assertFalse(self._viejo_historial.exists())

    def test_migrar_sin_archivos_viejos_no_hace_nada(self):
        repo_inv.migrar_formato_viejo()  # no debe reventar
        self.assertEqual(repo_inv.listar_rollos(), [])

    def test_migrar_es_idempotente(self):
        self._viejo_rollos.write_text(
            '[{"id": "0001", "nombre_textil": "TelaTest", "ancho": 1.5, '
            '"metros_iniciales": 10.0, "metros_restantes": 10.0, "fecha": "01/01/2026", "usos": []}]',
            encoding="utf-8",
        )
        repo_inv.migrar_formato_viejo()
        repo_inv.migrar_formato_viejo()  # no debe reventar ni duplicar
        self.assertEqual(len(repo_inv.listar_rollos()), 1)


class TestInventarioApagado(_ConRutaTemporalYCatalogo):
    """Con core.config.MODULOS_HABILITADOS["inventario"] en False (pedido
    de Bruno, 2026-09-16 — sacar un release con Inventario todavía
    pausado), las integraciones que cruzan a Cotizaciones/OPs tienen que
    quedar completamente inertes: aprobar una cotización no puede
    bloquearse ni tocar ningún rollo solo porque el módulo esté apagado."""

    def setUp(self):
        super().setUp()
        self._parche_modulo = mock.patch.dict(
            "core.config.MODULOS_HABILITADOS", {"inventario": False},
        )
        self._parche_modulo.start()
        self.addCleanup(self._parche_modulo.stop)

    def test_calcular_faltantes_siempre_vacio(self):
        # Sin ningún rollo cargado, con el módulo prendido esto SERÍA un
        # faltante — apagado, tiene que dar [] igual.
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)
        self.assertEqual(repo_inv.calcular_faltantes([p]), [])

    def test_calcular_faltantes_vacio_aunque_haya_poco_stock(self):
        repo_inv.crear_rollo("TelaTest", 1)  # a todas luces insuficiente
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)
        self.assertEqual(repo_inv.calcular_faltantes([p]), [])

    def test_consumir_para_op_no_toca_ningun_rollo(self):
        r = repo_inv.crear_rollo("TelaTest", 100)
        p = _producto_estandar(ancho=1.5, alto=10.0, cantidad=1)

        asignaciones = repo_inv.consumir_para_op([p], 4210, "Cliente ABC")

        self.assertEqual(asignaciones, [[]])
        actualizado = repo_inv.obtener_rollo(r["id"])
        self.assertEqual(actualizado["metros_restantes"], 100.0)  # intacto
        self.assertEqual(actualizado["usos"], [])  # ni un registro nuevo

    def test_avisos_stock_siempre_vacio(self):
        # Sin ningún rollo, con el módulo prendido esto generaría avisos
        # rojos (textil sin ningún rollo) — apagado, [] directo.
        self.assertEqual(repo_inv.avisos_stock(), [])

    def test_inventario_habilitado_por_defecto_si_la_clave_no_esta(self):
        with mock.patch.dict("core.config.MODULOS_HABILITADOS", {}, clear=True):
            self.assertTrue(repo_inv._inventario_habilitado())


# ══════════════════════════════════════════════════════════════════════════════
# metricas_rollo — las mismas 9 cifras que la tabla de materiales no textiles,
# para un rollo (pedido de Bruno, 2026-10-01: igualar las dos tablas de
# Inventario). Las diferencias vienen de que un rollo es un LOTE con una compra
# única y un material una bodega con promedio móvil.
# ══════════════════════════════════════════════════════════════════════════════

def _rollo(precio_compra=300000.0, iniciales=200.0, restantes=200.0,
           valor=10500.0, fecha="12/09/2026", usos=None):
    return {"id": "0001", "nombre_textil": "Jersey", "ancho": 1.6,
            "metros_iniciales": iniciales, "metros_restantes": restantes,
            "fecha": fecha, "precio_compra": precio_compra, "valor": valor,
            "proveedor": "Proveedor X", "estado": "activo", "usos": usos or []}


class TestCostoUnitarioRollo(unittest.TestCase):

    def test_es_el_precio_dividido_por_los_metros(self):
        self.assertEqual(repo_inv.costo_unitario_rollo(_rollo()), 1500.0)

    def test_sin_precio_de_compra_da_none(self):
        self.assertIsNone(repo_inv.costo_unitario_rollo(_rollo(precio_compra=None)))

    def test_precio_en_cero_cuenta_como_no_cargado(self):
        # crear_rollo guarda 0.0 cuando el campo viene vacío (es opcional): un 0
        # significa "no se sabe", no "salió gratis". Con un costo de 0 inventado,
        # la ganancia por metro saldría igual al precio de venta entero.
        self.assertIsNone(repo_inv.costo_unitario_rollo(_rollo(precio_compra=0.0)))

    def test_sin_metros_iniciales_da_none(self):
        self.assertIsNone(repo_inv.costo_unitario_rollo(_rollo(iniciales=0.0)))


class TestMetricasRollo(unittest.TestCase):

    def test_las_nueve_cifras_de_un_rollo_entero(self):
        met = repo_inv.metricas_rollo(_rollo(restantes=140.0))
        self.assertEqual(met["gasto_unitario"], 1500.0)
        self.assertEqual(met["gasto_total"], 300000.0)
        self.assertEqual(met["valor_unitario"], 10500.0)
        self.assertEqual(met["valor_restante"], 1470000.0)     # 140 x 10.500
        self.assertEqual(met["valor_vendido"], 630000.0)       # 60 gastados x 10.500
        self.assertEqual(met["ganancia_unitaria"], 9000.0)     # 10.500 - 1.500
        self.assertEqual(met["ganancia_total"], 540000.0)      # 60 x 9.000

    def test_el_gasto_del_mes_es_la_compra_solo_si_fue_este_mes(self):
        hoy = datetime.now().strftime("%d/%m/%Y")
        self.assertEqual(repo_inv.metricas_rollo(_rollo(fecha=hoy))["gasto_mes"], 300000.0)
        self.assertEqual(repo_inv.metricas_rollo(_rollo(fecha="12/01/2020"))["gasto_mes"], 0.0)

    def test_sin_precio_de_compra_los_gastos_son_none_no_cero(self):
        # El rollo costó algo, solo que no se cargó: "—" y no "$0", igual que en
        # la tabla de materiales.
        met = repo_inv.metricas_rollo(_rollo(precio_compra=0.0))
        self.assertIsNone(met["gasto_unitario"])
        self.assertIsNone(met["gasto_mes"])
        self.assertIsNone(met["gasto_total"])
        self.assertIsNone(met["ganancia_unitaria"])
        self.assertIsNone(met["ganancia_total"])

    def test_sin_valor_lo_de_venta_es_none(self):
        met = repo_inv.metricas_rollo(_rollo(valor=None))
        self.assertIsNone(met["valor_unitario"])
        self.assertIsNone(met["valor_restante"])
        self.assertIsNone(met["valor_vendido"])
        self.assertIsNone(met["ganancia_unitaria"])

    def test_un_rollo_sin_gastar_no_vendio_nada(self):
        met = repo_inv.metricas_rollo(_rollo(restantes=200.0))
        self.assertEqual(met["valor_vendido"], 0.0)
        self.assertEqual(met["ganancia_total"], 0.0)

    def test_la_ganancia_del_mes_sale_de_los_consumos_del_mes(self):
        hoy = datetime.now().strftime("%d/%m/%Y")
        usos = [
            {"tipo": "consumo", "fecha": hoy,
             "metros_restantes_anterior": 200.0, "metros_restantes_nuevo": 180.0},
            {"tipo": "consumo", "fecha": "12/01/2020",
             "metros_restantes_anterior": 180.0, "metros_restantes_nuevo": 140.0},
        ]
        met = repo_inv.metricas_rollo(_rollo(restantes=140.0, usos=usos))
        self.assertEqual(met["ganancia_mes"], 180000.0)    # 20 m de este mes x 9.000
        self.assertEqual(met["ganancia_total"], 540000.0)  # los 60 gastados

    def test_los_ajustes_manuales_no_cuentan_como_venta_del_mes(self):
        hoy = datetime.now().strftime("%d/%m/%Y")
        usos = [{"tipo": "ajuste", "fecha": hoy,
                 "metros_restantes_anterior": 200.0, "metros_restantes_nuevo": 140.0}]
        self.assertEqual(repo_inv.metricas_rollo(_rollo(restantes=140.0, usos=usos))["ganancia_mes"], 0.0)

    def test_tiene_las_mismas_claves_que_un_material(self):
        # Es lo que permite que las dos tablas usen el mismo render (celdasPlata
        # en menu.html): si una de las dos cambia de nombre una clave, se rompe.
        import core.repositorio_materiales as repo_mat
        material = {"valor": 100.0, "gasto_unitario": 50.0, "cantidad": 10.0,
                    "gasto_acumulado": 500.0, "vendido_acumulado": 0.0,
                    "ganancia_acumulada": 0.0, "historial": []}
        self.assertEqual(sorted(repo_inv.metricas_rollo(_rollo())),
                          sorted(repo_mat.metricas_material(material)))


if __name__ == "__main__":
    unittest.main()
