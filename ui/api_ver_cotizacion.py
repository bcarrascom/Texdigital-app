"""
ui/api_ver_cotizacion.py
Lógica de ver-cotizacion.html — instanciada una sola vez por
ui.api_app.ApiApp (ver docstring de ese módulo). Ya no navega por su
cuenta: eliminar_cotizacion/aprobar_cotizacion devuelven éxito/fracaso y
es ApiApp quien decide a dónde ir después.
"""

import threading
from core.navegador import abrir_html

from core.repositorio_cotizaciones import (
    cargar_cotizacion,
    eliminar_cotizacion as _eliminar_cotizacion,
    guardar_cotizacion,
    listar_cotizaciones,
    producto_desde_json,
    recalcular_descuentos,
)
from core import lista_precios
from core.precios import costo_producto, explicar_descuento, manual_valido, ml_o_area_facturable_por_producto
from core.presentar_cotizacion import generar_html
from core.repositorio_inventario import calcular_faltantes, consumir_para_op, division_propuesta
from core.repositorio_materiales import (
    materiales_para_producto, claves_consumo,
    consumir_para_op as consumir_materiales_para_op,
)
from core.reportes_inventario import actualizar_reportes
from ui.dialogo_aprobar import promover_a_op
from core import correos
from ui.api_correos import ApiCorreos, estado_envio, resumen_envio


def _iso_a_dma(iso: str) -> str:
    """"2026-08-23" -> "23/08/2026" (los <input type=date> del HTML dan
    ISO; promover_a_op/el resto del sistema usa dd/mm/aaaa)."""
    anio, mes, dia = iso.split("-")
    return f"{dia}/{mes}/{anio}"


def _texto_caja(caja) -> str:
    """Mismo criterio que ui.api_ver_op._texto_caja — duplicado a propósito,
    ver ui/api_ver_despacho.py. La pantalla dibuja "caja" como etiqueta: el
    objeto de caja (perfil/luces/fp) tumbaba la página entera."""
    if isinstance(caja, dict):
        return caja.get("perfil") or "Con caja"
    return caja or "Sin caja"


def _producto_a_json_pantalla(p_json: dict, p_interno: dict, costo: dict) -> dict:
    """Producto en el shape que espera ver-cotizacion.html — mismos
    campos independiente del tipo, vacíos los que no correspondan."""
    es_bl = "tela" in p_interno
    return {
        "tipo":          "backlight" if es_bl else "estandar",
        "producto":      "" if es_bl else p_interno.get("producto", ""),
        "textil":        "" if es_bl else p_interno.get("textil", ""),
        "impresion":     "" if es_bl else p_interno.get("impresion", ""),
        "estructuras":   [] if es_bl else list(p_interno.get("estructuras", [])),
        "terminaciones": list(p_interno.get("terminaciones", [])),
        "tela":          p_interno.get("tela", "") if es_bl else "",
        "caja":          _texto_caja(p_interno.get("caja", "")) if es_bl else "",
        "externa":       bool(p_interno.get("impresion_externa")),
        "tema":          p_interno.get("tema", ""),
        "obs":           p_interno.get("obs", ""),
        "ancho":         p_interno.get("ancho", 0.0),
        "alto":          p_interno.get("alto", 0.0),
        "cantidad":      p_interno.get("cantidad", 0),
        "ml":            None if es_bl else costo["ml_o_area"],
        "m2":            costo["ml_o_area"] if es_bl else None,
        "total":         costo["total"],
    }


def _poner_manual(destino: dict, clave: str, manual) -> None:
    limpio = manual_valido(manual)
    if limpio is None:
        destino.pop(clave, None)
    else:
        destino[clave] = limpio


class ApiVerCotizacion:

    def __init__(self):
        # pywebview corre CADA llamada JS→Python en un hilo nuevo (no hay
        # cola ni serialización de su parte) — sin este lock, dos clicks
        # en "Aprobar" casi simultáneos (o cualquier otro doble disparo del
        # mismo botón) corren aprobar_cotizacion() en paralelo: los dos
        # hilos leen la cotización todavía activa, los dos pasan el chequeo
        # de stock, y los dos descuentan de Inventario — se vio en vivo con
        # la OP 1001 (Taslan: se descontaron 4 m en vez de 2, dos entradas
        # de consumo idénticas en el rollo). El lock serializa las
        # aprobaciones: la segunda espera a que la primera termine de
        # archivar la cotización, así que la encuentra inactiva y corta
        # sola en el chequeo de "cotización inexistente", sin tocar stock.
        self._lock_aprobar = threading.Lock()

    def numero_adyacente(self, numero, direccion: str) -> int | None:
        """Flechas ←/→ de ver-cotizacion.html: el número de la cotización
        siguiente/anterior en el mismo orden en que ya se listan hoy en el
        menú (listar_cotizaciones(): más nueva primero) — con vuelta (de
        la más antigua salta a la más nueva y viceversa). None si `numero`
        no está en la lista o no hay ninguna otra cotización guardada."""
        numeros = [c["numero"] for c in listar_cotizaciones()]
        numero = int(numero) if numero is not None else None
        if numero not in numeros or len(numeros) < 2:
            return None
        i = numeros.index(numero)
        paso = 1 if direccion == "siguiente" else -1
        return numeros[(i + paso) % len(numeros)]

    def obtener_cotizacion(self, numero) -> dict | None:
        datos = cargar_cotizacion(int(numero))
        if datos is None:
            return None
        datos = recalcular_descuentos(datos)  # deja Neto/NetoTotal/IVA/Total al día

        productos_json = datos.get("productos", [])
        # Con SU lista de precios, no con los de hoy (ver core.lista_precios):
        # si cambiaron, "cambios_precios" lo dice y el usuario decide.
        productos_internos, kwargs = lista_precios.internos_congelados(datos)
        facturables = ml_o_area_facturable_por_producto(productos_internos, **kwargs)
        costos = [
            costo_producto(p, ml_o_area_facturable=f, **kwargs)
            for p, f in zip(productos_internos, facturables)
        ]

        impresion     = sum(c["costo_impresion"] for c in costos)
        estructuras   = sum(c.get("costo_estructuras", 0.0) for c in costos)
        terminaciones = sum(c.get("costo_terminaciones", 0.0) for c in costos)

        despacho = datos.get("Despacho")
        instalacion = datos.get("Instalacion")
        descuento_pct = datos.get("Descuento", 0.0) or 0.0
        totales = lista_precios.totales(datos, productos_internos, kwargs)

        # Mismo criterio que core.presentar_cotizacion.generar_html: si
        # ganó el descuento automático por volumen, se muestra SU %, no el
        # manual del contacto (que en ese caso no fue el que se aplicó).
        # descuento_textil_pct puede salir con muchos decimales (es un %
        # derivado de un monto en pesos, ver core.precios.descuento_textil)
        # — se redondea a 1 decimal para mostrar, la pantalla lo interpola
        # directo sin formatear (ver ver-cotizacion.html).
        if totales["fuente_descuento"] == "textil":
            descuento_pct_mostrado = round(totales["descuento_textil_pct"], 1)
        else:
            descuento_pct_mostrado = descuento_pct

        # De dónde sale el descuento, total y por producto (pedido de Bruno,
        # 2026-11-06): la pantalla lo muestra en cada ficha y en la plata, y
        # deja cambiarlo (ver guardar_descuentos).
        descuento = explicar_descuento(productos_internos, **lista_precios.argumentos_descuento(datos), **kwargs)
        del descuento["totales"]
        productos = [
            {**_producto_a_json_pantalla(pj, pi, c), "descuento": dp}
            for pj, pi, c, dp in zip(productos_json, productos_internos, costos, descuento["productos"])
        ]
        del descuento["productos"]

        return {
            "numero":       datos.get("Cotizacion"),
            "nombre":       datos.get("Nombre", ""),
            "empresa":      datos.get("Empresa", ""),
            "rut":          datos.get("RUT", ""),
            "razon_social": datos.get("Razon Social", ""),
            "contacto":     datos.get("Contacto", ""),
            "email":        datos.get("Email", ""),
            "condicion":    datos.get("Condicion de pago", ""),
            "fecha":        datos.get("Fecha", ""),
            "descripcion":  datos.get("Descripcion", ""),
            "totales": {
                "impresion":       impresion or None,
                "estructuras":     estructuras or None,
                "terminaciones":   terminaciones or None,
                "despacho":        despacho,
                "instalacion":     instalacion,
                "neto":            totales["neto"],
                "descuento_pct":   descuento_pct_mostrado,
                "descuento_monto": totales["descuento"],
                "fuente_descuento": totales["fuente_descuento"],
                "neto_total":      totales["neto_total"],
                "iva_pct":         totales["iva_pct"],
                "iva":             totales["iva"],
                "total":           totales["total"],
            },
            "descuento": descuento,
            "productos": productos,
            # None, o qué cambiaría con los precios de hoy (ver
            # core.lista_precios.cambios): la pantalla avisa y el usuario decide.
            "cambios_precios": lista_precios.cambios(datos),
            # El último correo con que se le mandó al cliente (ver ui/api_correos.py).
            "ultimo_correo": resumen_envio((datos.get("Correos") or [None])[-1]),
            # Con los correos a clientes desactivados, la pantalla no ofrece
            # "Enviar correo" ni muestra el estado del envío.
            "correo_al_cliente": correos.al_cliente_activo(),
            # "sin_enviar", "con_cambios" o "al_dia" (ver ui/api_correos.estado_envio).
            "estado_correo": estado_envio(datos),
        }

    def guardar_descuentos(self, numero, cambios: dict) -> dict | None:
        """Descuentos puestos a mano desde la cotización, sin entrar a editarla
        (pedido de Bruno, 2026-11-06; ver core.precios, "Descuentos puestos a
        mano"). `cambios` trae solo lo que cambia:

            {"productos": {"<índice>": manual | None},
             "despacho": manual | None, "instalacion": manual | None,
             "pedido": manual | None}

        manual = {"tipo": "pct" | "monto", "valor": n}; None lo quita (vuelve
        el automático). Se guarda al tiro, y devuelve la cotización como
        obtener_cotizacion (None si no existe)."""
        datos = cargar_cotizacion(int(numero))
        if datos is None:
            return None
        cambios = cambios or {}
        productos = datos.get("productos", [])
        for indice, manual in (cambios.get("productos") or {}).items():
            i = int(indice)
            if 0 <= i < len(productos):
                _poner_manual(productos[i], "DescuentoManual", manual)
        for clave, clave_json in lista_precios.CLAVES_MANUALES.items():
            if clave in cambios:
                _poner_manual(datos, clave_json, cambios[clave])
        recalcular_descuentos(datos, guardar=False)
        guardar_cotizacion(datos)
        return self.obtener_cotizacion(numero)

    def restablecer_descuentos(self, numero) -> dict | None:
        """"Restablecer descuentos": quita todos los puestos a mano y vuelven
        los automáticos. Devuelve la cotización como obtener_cotizacion."""
        datos = cargar_cotizacion(int(numero))
        if datos is None:
            return None
        for p in datos.get("productos", []):
            p.pop("DescuentoManual", None)
        for clave_json in lista_precios.CLAVES_MANUALES.values():
            datos.pop(clave_json, None)
        recalcular_descuentos(datos, guardar=False)
        guardar_cotizacion(datos)
        return self.obtener_cotizacion(numero)

    def actualizar_precios(self, numero) -> bool:
        """"Actualizar" en el aviso de precios: la cotización pasa a los
        precios de hoy (ver core.lista_precios.actualizar)."""
        datos = cargar_cotizacion(int(numero))
        if datos is None:
            return False
        lista_precios.actualizar(datos)
        recalcular_descuentos(datos)   # Neto/Total con la lista nueva, y la guarda
        guardar_cotizacion(datos)      # por si los totales no cambiaron
        return True

    def mantener_precios(self, numero) -> bool:
        """"Mantener" en el aviso de precios: se queda con los suyos y no se
        vuelve a avisar hasta que los precios de hoy cambien otra vez."""
        datos = cargar_cotizacion(int(numero))
        if datos is None:
            return False
        lista_precios.mantener(datos)
        guardar_cotizacion(datos)
        return True

    def eliminar_cotizacion(self, numero) -> bool:
        return _eliminar_cotizacion(int(numero))

    def imprimir_cotizacion(self, numero) -> None:
        datos = cargar_cotizacion(int(numero))
        if datos is None:
            return
        datos = recalcular_descuentos(datos)
        ruta_html = generar_html(datos)
        abrir_html(ruta_html)

    def verificar_materiales(self, numero) -> list[dict]:
        """Chequeo previo al botón "Aprobar →" de la cabecera — ANTES de
        abrir el diálogo de fechas, para avisar "no se puede aprobar" al
        toque (mismo espíritu que el aviso de nueva-cotizacion.html), en
        vez de dejar que el usuario elija fechas y recién ahí enterarse.
        Mismo cálculo que usa aprobar_cotizacion() para el bloqueo real —
        ver _faltantes_de(). Lo que se arregla repartiendo un producto entre
        varios rollos no bloquea: eso lo pregunta division_rollos."""
        return self._faltantes_de(numero, dividir=True)

    def division_rollos(self, numero) -> list[dict]:
        """Los productos que solo se pueden aprobar repartiendo sus unidades
        entre varios rollos (ver core.repositorio_inventario.division_propuesta),
        con el nombre de cada uno para mostrarlo. La pantalla le pregunta al
        usuario antes de abrir el diálogo de fechas (pedido de Bruno,
        2026-12-22); si acepta, aprueba con dividir=True."""
        datos = cargar_cotizacion(int(numero))
        if datos is None:
            return []
        productos_json = datos.get("productos", [])
        productos_internos = [producto_desde_json(p) for p in productos_json]
        division = division_propuesta(productos_internos)
        for d in division:
            p = productos_json[d["indice"]]
            d["producto"] = p.get("producto") or ("Backlight" if "Caja" in p else "")
            d["tema"] = p.get("Tema", "")
        return division

    def _faltantes_de(self, numero, dividir: bool = False) -> list[dict]:
        datos = cargar_cotizacion(int(numero))
        if datos is None:
            return []
        productos_internos = [producto_desde_json(p) for p in datos.get("productos", [])]
        return calcular_faltantes(productos_internos, dividir)

    def materiales_manuales_pendientes(self, numero) -> list[dict]:
        """Materiales tipo_consumo="manual" (ver core.repositorio_materiales)
        que aplican a los productos de esta cotización, por nombre y/o
        Estructuras — el frontend lo llama justo antes de abrir el diálogo
        de aprobar (ver-cotizacion.html), para pedir el monto gastado de
        cada uno ahí mismo, junto con las fechas de ingreso/entrega.
        Deduplicado por id: un material "manual" que aplica a varios
        productos de la misma cotización se pide UNA sola vez (mismo
        criterio que consumir_para_op de materiales — un monto total por
        OP, no uno por producto).

        Con el módulo Inventario apagado devuelve [] solo: materiales_para_producto
        ya es inerte ahí (ver core.repositorio_materiales._inventario_habilitado),
        así que el diálogo de aprobar no pide ningún monto."""
        datos = cargar_cotizacion(int(numero))
        if datos is None:
            return []
        productos_internos = [producto_desde_json(p) for p in datos.get("productos", [])]
        vistos: dict[str, dict] = {}
        for p in productos_internos:
            # claves_consumo, no p["producto"]: un backlight no tiene producto de
            # catálogo y responde a los nombres reservados "Backlight" y
            # "Backlight + Caja", y al perfil de su caja (ver
            # core.repositorio_materiales). Con el nombre crudo, un material
            # "manual" asociado a todos los backlight nunca se pedía.
            nombres_producto, nombres_estructuras = claves_consumo(p)
            for m in materiales_para_producto(nombres_producto, nombres_estructuras):
                if m.get("tipo_consumo") == "manual" and m["id"] not in vistos:
                    vistos[m["id"]] = {"id": m["id"], "nombre": m["nombre"], "tipo": m.get("tipo", "unidad")}
        return list(vistos.values())

    def aprobar_cotizacion(
        self, numero, ingreso, entrega, consumos_manuales: dict | None = None, aviso_para=None,
        dividir: bool = False,
    ) -> dict:
        """Único punto real de "aprobación" del sistema (no existe un
        estado de OP pendiente-de-aprobar aparte, ver ui/dialogo_aprobar.py)
        — por eso es acá, y no antes, donde se bloquea si faltan
        materiales y donde el consumo se da por real (ver
        core/repositorio_inventario.py::consumir_para_op, rollos de tela —
        y core/repositorio_materiales.py::consumir_para_op, materiales no
        textiles con fórmula, pedido de Bruno 2026-09-27). Devuelve
        {"ok": True} si aprobó, o {"ok": False, "faltantes": [...]} si
        frenó por stock insuficiente. ver-cotizacion.html ya chequeó esto
        ANTES de llegar acá (ver verificar_materiales/botón "Aprobar →" de
        la cabecera) — este bloqueo es la red de seguridad real por si el
        stock cambió mientras el diálogo de fechas estaba abierto (más de
        una instalación puede estar mirando el mismo Dropbox).

        `consumos_manuales` ({id_material: cantidad}) viene de
        materiales_manuales_pendientes(): el frontend ya le pidió esos
        montos al usuario en el mismo diálogo de fechas, ANTES de llamar
        acá — los materiales con tipo_consumo="manual" no bloquean la
        aprobación si falta alguno (a diferencia de los rollos), esos
        simplemente no se descuentan (ver docstring de
        core.repositorio_materiales.consumir_para_op).

        Todo el cuerpo corre bajo self._lock_aprobar (ver __init__): dos
        llamadas concurrentes a esta función (pywebview corre cada llamada
        JS→Python en su propio hilo) quedan serializadas, así la segunda
        siempre ve el resultado de la primera antes de decidir nada.

        `aviso_para`: a quién va el correo de la OP nueva, tal como lo dejó el
        diálogo Aprobar (que muestra la lista de "Reciben las OPs"). Vacío o
        con los correos automáticos de OPs apagados, no sale. El correo va a
        la bandeja (core/bandeja.py): si no se pudo armar, la OP igual queda
        aprobada y la respuesta trae {"aviso": {"ok": False, "error"}}.

        `dividir`: el usuario aceptó repartir entre varios rollos los
        productos que no caben en uno solo (ver division_rollos)."""
        r = self._aprobar(numero, ingreso, entrega, consumos_manuales, bool(dividir))
        if r.get("ok") and aviso_para and correos.automatico_activo("ops"):
            try:
                r["aviso"] = ApiCorreos().avisar_op_nueva(numero, aviso_para)
            except Exception as e:
                r["aviso"] = {"ok": False, "error": f"No se pudo preparar el correo de la OP: {e}"}
        return r

    def _aprobar(self, numero, ingreso, entrega, consumos_manuales: dict | None = None,
                 dividir: bool = False) -> dict:
        with self._lock_aprobar:
            datos = cargar_cotizacion(int(numero))
            if datos is None:
                return {"ok": False, "faltantes": []}

            faltantes = self._faltantes_de(numero, dividir)
            if faltantes:
                return {"ok": False, "faltantes": faltantes}

            productos_json = datos.get("productos", [])
            productos_internos = [producto_desde_json(p) for p in productos_json]
            # Lo que cobró la cotización, producto por producto: cada consumo
            # lo guarda para el reporte mensual (ver core.lista_precios).
            cobros = lista_precios.cobros_por_producto(datos)
            asignaciones = consumir_para_op(productos_internos, int(numero), datos.get("Empresa", ""), cobros,
                                            dividir=dividir)
            # Se graba en el producto ANTES de crear la OP (promover_a_op copia
            # `datos` tal cual) — así el panel de producción (display_op.html)
            # sabe de qué rollo(s) sacar la tela de cada producto sin tener que
            # recalcular nada: la decisión ya se tomó acá, una sola vez.
            for producto_json, rollos_usados in zip(productos_json, asignaciones):
                if rollos_usados:
                    producto_json["RollosUsados"] = rollos_usados

            consumir_materiales_para_op(
                productos_internos, int(numero), datos.get("Empresa", ""), consumos_manuales, cobros=cobros,
            )

            # La OP se lleva la lista de precios con que se cotizó (ver
            # core.lista_precios): una cotización vieja que nunca se abrió no la
            # tiene todavía.
            lista_precios.congelar(datos)
            promover_a_op(datos, _iso_a_dma(ingreso), _iso_a_dma(entrega))
            # El reporte mensual de Inventario cuenta el consumo en el
            # momento. Si falla, la OP ya está aprobada: el reporte se vuelve
            # a armar igual la próxima vez que se abra su página.
            try:
                actualizar_reportes()
            except Exception:
                pass
            return {"ok": True}
