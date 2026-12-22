"""
ui/api_app.py
Clase Api ÚNICA de la ventana principal de la app. La ventana carga la
interfaz de React (frontend/dist/index.html, servida por el servidor HTTP
interno de pywebview — los módulos ES no cargan sobre file://) y TODA la
navegación es del cliente (React Router): Python no navega nunca, solo
sirve datos y hace lo que se le pide. Con `--dev` (ver main.py) carga en
cambio el servidor de Vite (http://localhost:5173), para tener recarga en
caliente dentro de la app real.

La lógica de cada parte vive en su propia clase (ApiMenu,
ApiVerCotizacion, ApiVerOp, ApiHistorialOps, ApiCotizacion, despachos,
inventario — cada una en su archivo): esta clase las instancia UNA vez y
les delega, para que React vea un solo objeto (window.pywebview.api).

La resolución de cada llamada es dinámica (get_nested_attribute en
webview/util.py), no una lista fija: agregar un método acá alcanza para
que React lo pueda llamar.

El panel de producción es su propia ventana aparte, con su propia API, sin
relación con esta clase (ver ui/panel_produccion.py).
"""

import json
import sys
import threading
from datetime import datetime

from core import config as _config
from core.config import MODULOS_HABILITADOS
from core import catalogo as _catalogo
from core import bandeja, correos
from core.repositorio import cargar_preferencias, guardar_preferencia as _guardar_preferencia
from core.repositorio_inventario import migrar_formato_viejo as _migrar_inventario_formato_viejo
from core.rutas import DOCS as _DOCS, FRONTEND
from core.version import VERSION

from ui.api_menu import ApiMenu
from ui.api_ver_cotizacion import ApiVerCotizacion
from ui.api_ver_op import ApiVerOp
from ui.api_historial_ops import ApiHistorialOps
from ui.api_cotizacion import ApiCotizacion
from ui.api_ver_despacho import ApiVerDespacho
from ui.api_asignar_despacho import ApiAsignarDespacho
from ui.api_gestionar_direcciones import ApiGestionarDirecciones
from ui.api_inventario import ApiInventario
from ui.api_configuracion import ApiConfiguracion
from ui.api_correos import ApiCorreos, anotar_aviso
from ui.api_actualizacion import ApiActualizacion


def _abrir_manual_usuario() -> None:
    """Abre el manual de usuario (docs/Manual_de_Uso.pdf) con el visor de
    PDF por defecto del SO."""
    ruta = _DOCS / "Manual_de_Uso.pdf"
    if not ruta.exists():
        return
    ruta = str(ruta)
    if sys.platform == "win32":
        import os
        os.startfile(ruta)
    elif sys.platform == "darwin":
        import subprocess
        subprocess.run(["open", ruta])
    else:
        import subprocess
        subprocess.run(["xdg-open", ruta])


class ApiApp:

    def __init__(self, url_dev: str | None = None):
        self._ventana = None
        # Servidor de Vite en vez del build (ver `--dev` en main.py).
        self._url_dev = url_dev
        # Ruta actual de React Router (ver notificar_ruta) — la usa la X
        # nativa para decidir entre "Volver" y cerrar la app.
        self._ruta_react = "/"

        self._menu = ApiMenu()
        self._ver_cotizacion = ApiVerCotizacion()
        self._ver_op = ApiVerOp()
        self._historial_ops = ApiHistorialOps()
        self._cotizacion = ApiCotizacion()
        self._ver_despacho = ApiVerDespacho()
        self._asignar_despacho = ApiAsignarDespacho()
        self._gestionar_direcciones = ApiGestionarDirecciones()
        self._inventario = ApiInventario()
        self._configuracion = ApiConfiguracion()
        self._correos = ApiCorreos()
        # Busca una versión nueva al abrir, en segundo plano; el menú la
        # ofrece si hay. "--actualizado": la abrió el script de
        # core.actualizador recién terminado el reemplazo.
        self._actualizacion = ApiActualizacion(recien_actualizado="--actualizado" in sys.argv)
        self._actualizacion.buscar()
        _migrar_inventario_formato_viejo()
        # Los textiles, estructuras y terminaciones agregados o renombrados
        # en Configuración (ver core.catalogo).
        _catalogo.refrescar()

    # ── Arranque ─────────────────────────────────────────────────────────────

    def crear_ventana(self):
        """Crea la única ventana de la app. Llamar UNA vez, antes de
        webview.start() (ver main.py) — junto con
        ui.panel_produccion.preparar_panel_oculto()."""
        import webview
        # Ruta pelada, sin file:// a propósito: pywebview la sirve con su
        # servidor HTTP interno (ver webview/util.py::is_local_url).
        url = self._url_dev or str(FRONTEND / "index.html")
        if not self._url_dev and not (FRONTEND / "index.html").exists():
            raise FileNotFoundError(
                f"No existe {FRONTEND / 'index.html'} — correr `npm run build` en frontend/."
            )
        self._ventana = webview.create_window(
            "TexDigital",
            url=url,
            js_api=self,
            width=1360,
            height=860,
        )
        self._ventana.events.closing += self._al_cerrar_nativo
        # Cada correo que sale, salga de donde salga, muestra la animación
        # "Correo enviado" y después su aviso (ver core.correos.al_enviar y
        # components/CorreoEnviado).
        correos.al_enviar(self._correo_enviado)
        correos.al_enviando(self._enviando_correo)
        # La bandeja de los correos automáticos (core/bandeja.py): anota en la
        # OP o cotización cómo va cada uno, avisa si uno no pudo salir, y
        # arranca el hilo que los envía (lo que quedó de antes sale ya).
        bandeja.al_cambiar(anotar_aviso)
        bandeja.al_cambiar(self._aviso_bandeja)
        bandeja.iniciar()
        return self._ventana

    def _al_cerrar_nativo(self):
        """La X nativa de la ventana: en el inicio (el menú) cierra la app
        entera; en cualquier otra pantalla se comporta como "← Volver"
        (window.TD.volver, ver frontend/src/router/RutasAnimadas.jsx)."""
        if self._ruta_react in ("", "/"):
            from ui.panel_produccion import salir_app
            salir_app()
            return None
        # En un hilo aparte: no bloquear el evento nativo de cierre esperando
        # a la página.
        threading.Timer(0, lambda: self._ventana.run_js("window.TD && TD.volver && TD.volver()")).start()
        return False  # cancela el cierre nativo — React ya volvió

    # ── Contrato común ───────────────────────────────────────────────────────

    def obtener_contexto(self, pantalla: str | None = None, argumentos: dict | None = None) -> dict:
        """El contexto común de la app (lo pide UNA vez al arrancar, ver
        frontend/src/context/AppContext.jsx). Con `pantalla`, además lo
        propio de esa pantalla según los argumentos de su ruta — hoy solo
        Nueva cotización lo necesita."""
        preferencias = cargar_preferencias()
        hoy = datetime.now()
        ctx = {
            "version":             VERSION,
            "escala_ui":           preferencias.get("escala_ui", 1),
            "hoy_iso":             hoy.strftime("%Y-%m-%d"),
            "fecha":               hoy.strftime("%d-%m-%Y"),
            "modulos_habilitados": MODULOS_HABILITADOS,
            "stock_minimo_ml":     _config.STOCK_MINIMO_ML,
        }
        if pantalla == "nueva-cotizacion":
            args = argumentos or {}
            ctx.update(self._cotizacion.contexto_extra(args.get("editar"), args.get("pendiente")))
        return ctx

    def guardar_preferencia(self, clave: str, valor) -> bool:
        _guardar_preferencia(clave, valor)
        return True

    def abrir_manual(self) -> None:
        _abrir_manual_usuario()

    def notificar_ruta(self, ruta: str) -> None:
        """React avisa en cada cambio de ruta (ver frontend/src/router) —
        solo para que la X nativa sepa si está en el inicio o no (ver
        _al_cerrar_nativo)."""
        self._ruta_react = ruta or "/"

    def poner_titulo(self, titulo: str) -> None:
        """Título de la ventana nativa — pywebview no lo sincroniza solo
        con document.title."""
        if self._ventana is not None:
            self._ventana.set_title(titulo or "TexDigital")

    def _correo_enviado(self, msg, destinatarios) -> None:
        if self._ventana is None:
            return
        asunto = str(msg.get("Subject", "")).removeprefix("[Prueba] ")
        texto = f"Enviado a {', '.join(destinatarios)}: {asunto}"
        self._ventana.run_js(f"window.TD && TD.correoEnviado && TD.correoEnviado({json.dumps(texto)})")

    def _enviando_correo(self, activo) -> None:
        """El indicador "Enviando correo" de la esquina (CorreoEnviado.jsx):
        uno más mientras se conecta y envía, uno menos al terminar."""
        if self._ventana is None:
            return
        funcion = "correoEnviando" if activo else "correoTermino"
        self._ventana.run_js(f"window.TD && TD.{funcion} && TD.{funcion}()")

    def _aviso_bandeja(self, item, estado) -> None:
        """La bandeja cambió: la ventana se entera (td:bandeja; Ver OP relee
        el estado de su correo). Un correo que no pudo salir se avisa la
        primera vez; después se reintenta solo, sin repetir el aviso."""
        if self._ventana is not None:
            self._ventana.run_js("window.dispatchEvent(new CustomEvent('td:bandeja'))")
        if estado == "error" and item.get("intentos") == 1:
            asunto = item.get("meta", {}).get("asunto", "un correo")
            self._aviso(f"No se pudo enviar «{asunto}»: {item.get('error')} Queda pendiente y se volverá a intentar.",
                        "error", 10000)

    def _aviso(self, texto: str, tipo: str = "aviso", ms: int = 5000) -> None:
        if self._ventana is None:
            return
        script = f"window.TD && TD.aviso({json.dumps(texto)}, {json.dumps(tipo)}, {ms})"
        self._ventana.evaluate_js(script)

    # ── Actualizaciones (ver ui/api_actualizacion.py) ───────────────────────

    def estado_actualizacion(self) -> dict:
        return self._actualizacion.estado()

    def buscar_actualizacion(self) -> dict:
        return self._actualizacion.buscar()

    def buscar_versiones_prueba(self, contrasena) -> dict:
        return self._actualizacion.buscar_betas(contrasena)

    def instalar_actualizacion(self) -> dict:
        return self._actualizacion.instalar()

    # ── Menú ─────────────────────────────────────────────────────────────────

    def obtener_resumen(self) -> dict:
        return self._menu.obtener_resumen()

    def ir(self, destino: str) -> None:
        """Lo único que React no puede abrir por su cuenta: otra ventana."""
        if destino == "panel_produccion":
            if sys.platform == "darwin":
                from ui.panel_produccion import mostrar_panel_mac
                mostrar_panel_mac()
            else:
                from ui.panel_produccion import mostrar_panel
                mostrar_panel()
        else:
            self._aviso(f'Todavía no hay pantalla para "{destino}".', "aviso")

    # ── Ver cotización ───────────────────────────────────────────────────────

    def obtener_cotizacion(self, numero) -> dict | None:
        return self._ver_cotizacion.obtener_cotizacion(numero)

    def cotizacion_adyacente(self, numero, direccion: str) -> int | None:
        """Cuál es la cotización vecina (←/→, ver ApiVerCotizacion.
        numero_adyacente) — la navegación la hace React Router."""
        return self._ver_cotizacion.numero_adyacente(numero, direccion)

    # El aviso "cambiaron precios" de Ver cotización (ver core.lista_precios).
    def actualizar_precios_cotizacion(self, numero) -> bool:
        return self._ver_cotizacion.actualizar_precios(numero)

    def mantener_precios_cotizacion(self, numero) -> bool:
        return self._ver_cotizacion.mantener_precios(numero)

    def guardar_descuentos_cotizacion(self, numero, cambios) -> dict | None:
        return self._ver_cotizacion.guardar_descuentos(numero, cambios)

    def restablecer_descuentos_cotizacion(self, numero) -> dict | None:
        return self._ver_cotizacion.restablecer_descuentos(numero)

    def eliminar_cotizacion(self, numero) -> None:
        self._ver_cotizacion.eliminar_cotizacion(numero)

    def imprimir_cotizacion(self, numero) -> None:
        self._ver_cotizacion.imprimir_cotizacion(numero)

    def verificar_materiales_cotizacion(self, numero) -> list[dict]:
        return self._ver_cotizacion.verificar_materiales(numero)

    def division_rollos_cotizacion(self, numero) -> list[dict]:
        return self._ver_cotizacion.division_rollos(numero)

    def aprobar_cotizacion(self, numero, ingreso, entrega, consumos_manuales: dict | None = None, aviso_para=None,
                           dividir: bool = False) -> dict:
        return self._ver_cotizacion.aprobar_cotizacion(numero, ingreso, entrega, consumos_manuales, aviso_para,
                                                       dividir)

    def materiales_manuales_pendientes(self, numero) -> list[dict]:
        return self._ver_cotizacion.materiales_manuales_pendientes(numero)

    # ── Ver OP ───────────────────────────────────────────────────────────────

    def obtener_op(self, numero) -> dict | None:
        return self._ver_op.obtener_op(numero)

    def op_adyacente(self, numero, direccion: str) -> int | None:
        """La OP vecina (ver cotizacion_adyacente)."""
        return self._ver_op.numero_adyacente(numero, direccion)

    def imprimir_op(self, numero) -> None:
        self._ver_op.imprimir_op(numero)

    # recotizar_op/completar_op devuelven si se pudo: la pantalla decide
    # adónde ir después.
    def recotizar_op(self, numero, aviso_para=None) -> bool:
        ok = self._ver_op.recotizar_op(numero, aviso_para)
        if not ok:
            self._aviso("No se pudo recotizar: la OP ya no está activa.", "error")
        return ok

    def reenviar_op(self, numero, para) -> dict:
        return self._ver_op.reenviar_op(numero, para)

    def completar_op(self, numero) -> bool:
        ok = self._ver_op.completar_op(numero)
        if not ok:
            self._aviso("No se pudo completar: la OP ya no está activa.", "error")
        return ok

    def guardar_op_inser(self, numero, marcado) -> bool:
        return self._ver_op.guardar_op_inser(numero, marcado)

    # ── Historial de OPs ─────────────────────────────────────────────────────

    def obtener_historial(self, anio, mes) -> list[dict]:
        return self._historial_ops.obtener_historial(anio, mes)

    def buscar_historial(self, filtros: dict) -> list[dict]:
        return self._historial_ops.buscar_historial(filtros)

    # ── Nueva cotización ─────────────────────────────────────────────────────

    def obtener_catalogos(self) -> dict:
        return self._cotizacion.obtener_catalogos()

    def calcular_productos(self, productos: list) -> list[dict | None]:
        return self._cotizacion.calcular_productos(productos)

    def calcular_descuentos(self, estado: dict) -> dict:
        return self._cotizacion.calcular_descuentos(estado)

    def guardar_progreso(self, estado: dict) -> dict:
        return self._cotizacion.guardar_progreso(estado)

    def numero_disponible(self, numero, propio=None) -> bool:
        return self._cotizacion.numero_disponible(numero, propio)

    def verificar_materiales(self, productos: list) -> list[dict]:
        return self._cotizacion.verificar_materiales(productos)

    def guardar_cotizacion(self, estado: dict, abrir: bool = False) -> dict:
        return self._cotizacion.guardar_cotizacion(estado, abrir)

    def guardar_cliente(self, empresa, rut, razon_social) -> dict:
        return self._cotizacion.guardar_cliente(empresa, rut, razon_social)

    def guardar_contacto(self, contacto, email, descuento, condicion) -> None:
        self._cotizacion.guardar_contacto(contacto, email, descuento, condicion)

    # ── Despachos ─────────────────────────────────────────────────────────────

    def marcar_despacho_entregado(self, numero) -> bool:
        return self._menu.marcar_despacho_entregado(numero)

    def eliminar_despachos(self, numeros: list) -> int:
        return self._menu.eliminar_despachos(numeros)

    # ── Direcciones (compartido por asignar-despacho y ver-despacho) ──────────

    def cargar_todas_direcciones(self) -> list[dict]:
        return self._asignar_despacho.cargar_todas_direcciones()

    def cargar_regiones(self) -> list[str]:
        return self._asignar_despacho.cargar_regiones()

    # ── Asignar despacho ─────────────────────────────────────────────────────

    def obtener_asignacion_despacho(self, numero) -> dict | None:
        return self._asignar_despacho.obtener(numero)

    def cargar_clientes_direccion(self) -> list[dict]:
        return self._asignar_despacho.cargar_clientes()

    def guardar_direccion_nueva(self, direccion: dict) -> dict:
        return self._asignar_despacho.guardar_direccion_nueva(direccion)

    def asignar_direccion_productos(self, numero_op, indices: list, direccion: dict) -> None:
        self._asignar_despacho.asignar_a_productos(numero_op, indices, direccion)

    def quitar_direccion_productos(self, numero_op, indices: list) -> None:
        self._asignar_despacho.quitar_de_productos(numero_op, indices)

    # ── Ver despacho ─────────────────────────────────────────────────────────

    def obtener_despacho(self, numero) -> dict | None:
        return self._ver_despacho.obtener(numero)

    def generar_guia_despacho(self, numero_op, items: list, observaciones: str = "") -> dict | None:
        return self._ver_despacho.generar_guia(numero_op, items, observaciones)

    def reimprimir_guia(self, numero_guia) -> bool:
        return self._ver_despacho.reimprimir_guia(numero_guia)

    # ── Gestionar direcciones (submódulo de Despachos) ────────────────────────

    def listar_direcciones_gestion(self) -> list[dict]:
        return self._gestionar_direcciones.listar_direcciones()

    def cargar_clientes_gestion(self) -> list[dict]:
        return self._gestionar_direcciones.cargar_clientes()

    def guardar_direccion_gestion(self, direccion: dict) -> dict:
        return self._gestionar_direcciones.guardar_direccion(direccion)

    def eliminar_direccion_gestion(self, id_) -> bool:
        return self._gestionar_direcciones.eliminar_direccion(id_)

    # ── Configuración › Textiles ─────────────────────────────────────────────

    def obtener_precios_textiles(self) -> dict:
        return self._configuracion.obtener_precios_textiles()

    def guardar_precios_textiles(self, datos) -> dict:
        return self._configuracion.guardar_precios_textiles(datos)

    def fijar_valor_rollos(self, nombre_textil, valor) -> dict:
        return self._configuracion.fijar_valor_rollos(nombre_textil, valor)

    def agregar_textil(self, datos) -> dict:
        return self._configuracion.agregar_textil(datos)

    def editar_textil(self, nombre_actual, datos) -> dict:
        return self._configuracion.editar_textil(nombre_actual, datos)

    def agregar_componente(self, tipo, datos) -> dict:
        return self._configuracion.agregar_componente(tipo, datos)

    def quitar_textil(self, nombre) -> dict:
        return self._configuracion.quitar_textil(nombre)

    def quitar_componente(self, tipo, nombre) -> dict:
        return self._configuracion.quitar_componente(tipo, nombre)

    # ── Configuración › Clientes y contactos ─────────────────────────────────

    def obtener_clientes(self) -> list[dict]:
        return self._configuracion.obtener_clientes()

    def crear_cliente(self, datos) -> dict:
        return self._configuracion.crear_cliente(datos)

    def editar_cliente(self, empresa_actual, datos) -> dict:
        return self._configuracion.editar_cliente(empresa_actual, datos)

    def eliminar_cliente(self, empresa) -> dict:
        return self._configuracion.eliminar_cliente(empresa)

    def obtener_contactos(self) -> list[dict]:
        return self._configuracion.obtener_contactos()

    def crear_contacto(self, datos) -> dict:
        return self._configuracion.crear_contacto(datos)

    def editar_contacto(self, nombre_actual, datos) -> dict:
        return self._configuracion.editar_contacto(nombre_actual, datos)

    def eliminar_contacto(self, nombre) -> dict:
        return self._configuracion.eliminar_contacto(nombre)

    # ── Correos (Configuración › Correos y "Enviar correo" de una cotización) ─

    def obtener_ajustes_correos(self) -> dict:
        return self._correos.obtener_ajustes_correos()

    def guardar_ajustes_correos(self, datos) -> dict:
        return self._correos.guardar_ajustes_correos(datos)

    def abrir_carpeta_correos(self) -> None:
        self._correos.abrir_carpeta_correos()

    def historial_correos(self, anio=None, mes=None) -> dict:
        return self._correos.historial_correos(anio, mes)

    def abrir_correo_historial(self, archivo) -> bool:
        return self._correos.abrir_correo_historial(archivo)

    def guardar_contrasena_correo(self, clave) -> dict:
        return self._correos.guardar_contrasena_correo(clave)

    def olvidar_contrasena_correo(self) -> None:
        self._correos.olvidar_contrasena_correo()

    def enviar_correo_de_prueba(self) -> dict:
        return self._correos.enviar_correo_de_prueba()

    def preparar_correo_cotizacion(self, numero) -> dict | None:
        return self._correos.preparar_correo_cotizacion(numero)

    def ver_pdf_cotizacion(self, numero) -> dict:
        return self._correos.ver_pdf_cotizacion(numero)

    def enviar_correo_cotizacion(self, numero, datos) -> dict:
        return self._correos.enviar_correo_cotizacion(numero, datos)

    def opciones_aviso(self, parte) -> dict:
        return self._correos.opciones_aviso(parte)

    def estado_bandeja(self) -> dict:
        return self._correos.estado_bandeja()

    def reintentar_bandeja(self) -> None:
        self._correos.reintentar_bandeja()

    def enviar_aviso_cotizacion_nueva(self, numero, para) -> dict:
        return self._correos.enviar_aviso_cotizacion_nueva(numero, para)

    # ── Configuración › Estructuras, Terminaciones, Cajas y Reglas ───────────

    def obtener_precios_componentes(self, tipo) -> dict:
        return self._configuracion.obtener_precios_componentes(tipo)

    def guardar_precios_componentes(self, tipo, filas) -> dict:
        return self._configuracion.guardar_precios_componentes(tipo, filas)

    def obtener_precios_cajas(self) -> dict:
        return self._configuracion.obtener_precios_cajas()

    def guardar_precios_cajas(self, cajas) -> dict:
        return self._configuracion.guardar_precios_cajas(cajas)

    def guardar_margenes_corte(self, margenes_cm) -> dict:
        return self._configuracion.guardar_margenes_corte(margenes_cm)

    def obtener_productos(self) -> list[dict]:
        return self._configuracion.obtener_productos()

    def obtener_materiales_backlight(self) -> list[dict]:
        return self._configuracion.obtener_materiales_backlight()

    def cargar_perfiles_catalogo(self) -> list[str]:
        return self._inventario.cargar_perfiles_catalogo()

    def agregar_producto(self, datos) -> dict:
        return self._configuracion.agregar_producto(datos)

    def renombrar_producto(self, actual, datos) -> dict:
        return self._configuracion.renombrar_producto(actual, datos)

    def quitar_producto(self, nombre) -> dict:
        return self._configuracion.quitar_producto(nombre)

    def obtener_reglas_cobro(self) -> dict:
        return self._configuracion.obtener_reglas_cobro()

    def guardar_reglas_cobro(self, reglas) -> dict:
        return self._configuracion.guardar_reglas_cobro(reglas)

    # ── Inventario: rollos ───────────────────────────────────────────────────

    def obtener_rollo(self, id_) -> dict | None:
        return self._inventario.obtener_rollo(id_)

    def listar_rollos(self) -> list[dict]:
        return self._inventario.listar_rollos()

    def cargar_textiles_inventario(self) -> list[str]:
        return self._inventario.cargar_textiles()

    def cargar_proveedores(self) -> list[str]:
        return self._inventario.cargar_proveedores()

    def guardar_proveedor(self, nombre) -> None:
        self._inventario.guardar_proveedor(nombre)

    def editar_proveedor(self, nombre_actual, nombre_nuevo) -> bool:
        return self._inventario.editar_proveedor(nombre_actual, nombre_nuevo)

    def eliminar_proveedor(self, nombre) -> bool:
        return self._inventario.eliminar_proveedor(nombre)

    def valor_sugerido_textil(self, nombre_textil) -> float | None:
        return self._inventario.valor_sugerido_textil(nombre_textil)

    def siguiente_id_rollo(self) -> str:
        return self._inventario.siguiente_id_rollo()

    def validar_id_rollo(self, texto) -> dict:
        return self._inventario.validar_id_rollo(texto)

    def crear_rollo(
        self, nombre_textil, metros_restantes,
        precio_compra=0.0, valor=None, proveedor="", id_=None,
    ) -> dict:
        return self._inventario.crear_rollo(nombre_textil, metros_restantes, precio_compra, valor, proveedor, id_)

    def editar_rollo(
        self, id_, nombre_textil,
        precio_compra=0.0, valor=None, proveedor="", nuevo_id=None,
    ) -> dict | None:
        return self._inventario.editar_rollo(id_, nombre_textil, precio_compra, valor, proveedor, nuevo_id)

    def cambiar_estado_rollo(self, id_, activo: bool) -> dict | None:
        return self._inventario.cambiar_estado_rollo(id_, activo)

    def decomisionar_rollo(self, id_) -> bool:
        return self._inventario.decomisionar_rollo(id_)

    def ajustar_restante_rollo(self, id_, nuevo_restante, descripcion: str = "") -> dict | None:
        return self._inventario.ajustar_restante_rollo(id_, nuevo_restante, descripcion)

    def ajustar_estado_rollo(self, id_, activo: bool, descripcion: str = "") -> dict | None:
        return self._inventario.ajustar_estado_rollo(id_, activo, descripcion)

    def eliminar_ajuste_rollo(self, id_rollo, id_ajuste) -> dict | None:
        return self._inventario.eliminar_ajuste_rollo(id_rollo, id_ajuste)

    # ── Inventario: materiales (ver ApiInventario) ─────────────────────────────

    def obtener_material(self, id_) -> dict | None:
        return self._inventario.obtener_material(id_)

    def listar_materiales(self) -> list[dict]:
        return self._inventario.listar_materiales()

    def cargar_nombres_materiales(self) -> list[str]:
        return self._inventario.cargar_nombres_materiales()

    def ingresar_material(
        self, nombre, cantidad, tipo="unidad", proveedor="",
        costo_total=None, costo_unitario=None,
        tipo_consumo=None, consumo_parametros=None,
        productos_asociados=None, estructuras_asociadas=None,
        fecha=None, valor=None,
    ) -> dict:
        return self._inventario.ingresar_material(
            nombre, cantidad, tipo, proveedor, costo_total, costo_unitario,
            tipo_consumo, consumo_parametros, productos_asociados, estructuras_asociadas,
            fecha, valor,
        )

    def editar_material(
        self, id_, nombre, tipo, valor=None, proveedor="",
        tipo_consumo=None, consumo_parametros=None,
        productos_asociados=None, estructuras_asociadas=None,
    ) -> dict | None:
        return self._inventario.editar_material(
            id_, nombre, tipo, valor, proveedor,
            tipo_consumo, consumo_parametros, productos_asociados, estructuras_asociadas,
        )

    def cargar_productos_catalogo(self) -> list[str]:
        return self._inventario.cargar_productos_catalogo()

    def cargar_estructuras_catalogo(self) -> list[str]:
        return self._inventario.cargar_estructuras_catalogo()

    def ajustar_cantidad_material(self, id_, nueva_cantidad, descripcion: str = "") -> dict | None:
        return self._inventario.ajustar_cantidad_material(id_, nueva_cantidad, descripcion)

    def ajustar_valor_material(self, id_, nuevo_valor, descripcion: str = "") -> dict | None:
        return self._inventario.ajustar_valor_material(id_, nuevo_valor, descripcion)

    def eliminar_ultimo_historial_material(self, id_material, id_entrada) -> dict | None:
        return self._inventario.eliminar_ultimo_historial_material(id_material, id_entrada)

    def eliminar_material(self, id_) -> None:
        self._inventario.eliminar_material(id_)

    # ── Inventario: tintas (ver ApiInventario) ───────────────────────────────

    def listar_tintas(self) -> list[dict]:
        return self._inventario.listar_tintas()

    def obtener_tinta(self, id_) -> dict | None:
        return self._inventario.obtener_tinta(id_)

    def crear_tinta(self, nombre, unidad="litro", proveedor="", cantidad=None, costo_total=None, fecha=None) -> dict:
        return self._inventario.crear_tinta(nombre, unidad, proveedor, cantidad, costo_total, fecha)

    def editar_tinta(self, id_, nombre, unidad, proveedor="") -> dict | None:
        return self._inventario.editar_tinta(id_, nombre, unidad, proveedor)

    def registrar_compra_tinta(self, id_, cantidad, costo_total=None, fecha=None, proveedor="", descripcion="") -> dict | None:
        return self._inventario.registrar_compra_tinta(id_, cantidad, costo_total, fecha, proveedor, descripcion)

    def registrar_consumo_tinta(self, id_, cantidad, fecha=None, descripcion="") -> dict | None:
        return self._inventario.registrar_consumo_tinta(id_, cantidad, fecha, descripcion)

    def eliminar_movimiento_tinta(self, id_, id_movimiento) -> dict | None:
        return self._inventario.eliminar_movimiento_tinta(id_, id_movimiento)

    def eliminar_tinta(self, id_) -> bool:
        return self._inventario.eliminar_tinta(id_)

    # ── Inventario: reportes mensuales ───────────────────────────────────────

    def abrir_reportes_inventario(self) -> list[dict]:
        return self._inventario.abrir_reportes()

    def obtener_reporte_inventario(self, anio, mes) -> dict | None:
        return self._inventario.obtener_reporte(anio, mes)
