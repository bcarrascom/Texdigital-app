"""
ui/api_inventario.py
Lógica de las dos tablas del panel de Inventario (menu.html) — instanciada
una sola vez por ui.api_app.ApiApp. Gestión de rollos de tela (CRUD sobre
core/repositorio_inventario.py) y, desde 2026-09-14, de materiales no
textiles (CRUD sobre core/repositorio_materiales.py) — más los catálogos
de nombres de textil (core.repositorio.TEXTILES), de materiales (nombres
YA cargados en la propia tabla, ver cargar_nombres_materiales) y de
proveedores (core.repositorio.cargar_proveedores/guardar_proveedor) para
el autocompletado de los formularios — mismo mecanismo que el campo
Cliente de gestionar-direcciones.html.
"""

from core import catalogo, repositorio
from core import repositorio_inventario as _repo
from core import repositorio_materiales as _repo_mat
from core import repositorio_tintas as _repo_tin
from core import reportes_inventario as _reportes


def _iso_a_dma(iso: str) -> str:
    """"yyyy-mm-dd" (lo que manda un <input type="date">) -> "dd/mm/aaaa"
    (lo que usa el resto del sistema) — mismo criterio que _iso_a_dma de
    ui/api_ver_cotizacion.py, acá para el panel "Restock" de
    ver-material.html (pedido de Bruno, 2026-09-29)."""
    anio, mes, dia = iso.split("-")
    return f"{dia}/{mes}/{anio}"


class ApiInventario:

    # Las 9 cifras del modelo económico (ver
    # core.repositorio_inventario.metricas_rollo) se agregan ACÁ, igual que en
    # materiales: son derivados que cambian con el paso del tiempo ("gasto este
    # mes") o cuentas de dos campos guardados, así que calcularlas al servir evita
    # que queden desactualizadas y le ahorra a la UI saber de dónde sale cada una.

    # El ancho también se agrega acá: es el del textil en Configuración (ver
    # core.repositorio_inventario.ancho_rollo), así que cambia con él.
    def _con_metricas_rollo(self, r: dict | None) -> dict | None:
        if r is not None:
            r.update(_repo.metricas_rollo(r))
            r["ancho"] = _repo.ancho_rollo(r)
        return r

    def listar_rollos(self) -> list[dict]:
        catalogo.refrescar()
        return [self._con_metricas_rollo(r) for r in _repo.listar_rollos()]

    def obtener_rollo(self, id_: str) -> dict | None:
        catalogo.refrescar()
        return self._con_metricas_rollo(_repo.obtener_rollo(id_))

    def cargar_textiles(self) -> list[str]:
        catalogo.refrescar()
        return repositorio.TEXTILES

    def cargar_proveedores(self) -> list[str]:
        return repositorio.cargar_proveedores()

    def guardar_proveedor(self, nombre: str) -> None:
        repositorio.guardar_proveedor(nombre)

    def editar_proveedor(self, nombre_actual: str, nombre_nuevo: str) -> bool:
        return repositorio.editar_proveedor(nombre_actual, nombre_nuevo)

    def eliminar_proveedor(self, nombre: str) -> bool:
        return repositorio.eliminar_proveedor(nombre)

    def valor_sugerido_textil(self, nombre_textil: str) -> float | None:
        return _repo.valor_sugerido_textil(nombre_textil)

    def siguiente_id_rollo(self) -> str:
        return _repo.siguiente_id()

    def validar_id_rollo(self, texto) -> dict:
        """{"id": "0042" | None, "error": mensaje | None} — ver core.repositorio_inventario.validar_id."""
        id_, error = _repo.validar_id(texto)
        return {"id": id_, "error": error}

    def crear_rollo(
        self, nombre_textil: str, metros_restantes,
        precio_compra=0.0, valor=None, proveedor="", id_=None,
    ) -> dict:
        """El rollo creado, o {"error": mensaje} si el número elegido ya no
        se puede usar (otra instalación lo tomó mientras se llenaba el formulario)."""
        try:
            return _repo.crear_rollo(nombre_textil, metros_restantes, precio_compra, valor, proveedor, id_)
        except ValueError as e:
            return {"error": str(e)}

    def editar_rollo(
        self, id_: str, nombre_textil: str,
        precio_compra=0.0, valor=None, proveedor="", nuevo_id=None,
    ) -> dict | None:
        """El rollo editado, None si no existe, o {"error": mensaje} si el
        número nuevo no se puede usar (y entonces no se cambia nada)."""
        catalogo.refrescar()
        try:
            return _repo.editar_rollo(id_, nombre_textil, precio_compra, valor, proveedor, nuevo_id)
        except ValueError as e:
            return {"error": str(e)}

    def cambiar_estado_rollo(self, id_: str, activo: bool) -> dict | None:
        return _repo.cambiar_estado_rollo(id_, activo)

    def decomisionar_rollo(self, id_: str) -> bool:
        return _repo.decomisionar_rollo(id_)

    def ajustar_restante_rollo(self, id_: str, nuevo_restante, descripcion: str = "") -> dict | None:
        return _repo.ajustar_restante(id_, nuevo_restante, descripcion)

    def ajustar_estado_rollo(self, id_: str, activo: bool, descripcion: str = "") -> dict | None:
        return _repo.ajustar_estado(id_, activo, descripcion)

    def eliminar_ajuste_rollo(self, id_rollo: str, id_ajuste: str) -> dict | None:
        return _repo.eliminar_ajuste(id_rollo, id_ajuste)

    # ── Materiales ────────────────────────────────────────────────────────
    # Las 9 cifras del modelo económico (ver
    # core.repositorio_materiales.metricas_material) se agregan ACÁ, no viven
    # en el JSON persistido: unas son derivados de 'historial' que cambian con
    # el simple paso del tiempo (un 1° de mes, la compra de ayer deja de
    # contar en "gasto este mes") y otras son cuentas de dos campos que sí
    # están guardados. Calcularlas al servir en vez de guardarlas evita que
    # queden desactualizadas, y le ahorra a la UI tener que saber de dónde
    # sale cada una.

    def _con_metricas(self, m: dict | None) -> dict | None:
        if m is not None:
            m.update(_repo_mat.metricas_material(m))
        return m

    def listar_materiales(self) -> list[dict]:
        return [self._con_metricas(m) for m in _repo_mat.listar_materiales()]

    def obtener_material(self, id_: str) -> dict | None:
        return self._con_metricas(_repo_mat.obtener_material(id_))

    def cargar_nombres_materiales(self) -> list[str]:
        return [m["nombre"] for m in _repo_mat.listar_materiales()]

    def ingresar_material(
        self, nombre: str, cantidad, tipo="unidad", proveedor="",
        costo_total=None, costo_unitario=None,
        tipo_consumo=None, consumo_parametros=None,
        productos_asociados=None, estructuras_asociadas=None,
        fecha=None, valor=None,
    ) -> dict:
        return self._con_metricas(
            _repo_mat.ingresar_material(
                nombre, cantidad, tipo, proveedor, costo_total, costo_unitario,
                tipo_consumo, consumo_parametros, productos_asociados, estructuras_asociadas,
                _iso_a_dma(fecha) if fecha else None, valor,
            )
        )

    def editar_material(
        self, id_: str, nombre: str, tipo: str, valor=None, proveedor="",
        tipo_consumo=None, consumo_parametros=None,
        productos_asociados=None, estructuras_asociadas=None,
    ) -> dict | None:
        return self._con_metricas(
            _repo_mat.editar_material(
                id_, nombre, tipo, valor, proveedor,
                tipo_consumo, consumo_parametros, productos_asociados, estructuras_asociadas,
            )
        )

    def cargar_productos_catalogo(self) -> list[str]:
        """Los nombres de producto a los que se puede asociar un material. Va
        "Backlight" primero, que NO es un producto del catálogo sino un tipo de
        producto (ver core.repositorio_materiales.PRODUCTO_BACKLIGHT): asociarle
        un material lo hace gastar en todo backlight, con caja o sin caja. Era lo
        que faltaba para la silicona, que se aplica a todos y no tenía ningún
        nombre al que colgarse (pedido de Bruno, 2026-10-01). Después
        "Backlight + Caja": solo los backlight con un perfil elegido (2026-10-25)."""
        catalogo.refrescar()
        return [_repo_mat.PRODUCTO_BACKLIGHT, _repo_mat.PRODUCTO_BACKLIGHT_CAJA] + list(repositorio.PRODUCTOS)

    def cargar_perfiles_catalogo(self) -> list[str]:
        """Los perfiles de caja de backlight: entre las "estructuras" asociables
        a un material, pero se cobran distinto (ver core.precios)."""
        return list(repositorio.PERFILES)

    def cargar_estructuras_catalogo(self) -> list[str]:
        """Las estructuras, y después los perfiles de caja de backlight: un
        material asociado a un perfil lo gasta cada backlight con caja de ese
        perfil (pedido de Bruno, 2026-10-25, ver
        core.repositorio_materiales.claves_consumo)."""
        catalogo.refrescar()
        return list(repositorio.ESTRUCTURAS_LEGADO) + [p for p in repositorio.PERFILES if p not in repositorio.ESTRUCTURAS_LEGADO]

    def ajustar_cantidad_material(self, id_: str, nueva_cantidad, descripcion: str = "") -> dict | None:
        return self._con_metricas(_repo_mat.ajustar_cantidad(id_, nueva_cantidad, descripcion))

    def ajustar_valor_material(self, id_: str, nuevo_valor, descripcion: str = "") -> dict | None:
        """Ajuste del precio de VENTA — hermano de ajustar_cantidad_material y
        el único camino desde la UI para cambiarlo (queda en el historial, ver
        core.repositorio_materiales.ajustar_valor). El costo no tiene método
        acá a propósito: sale de los restocks, no de un formulario."""
        return self._con_metricas(_repo_mat.ajustar_valor(id_, nuevo_valor, descripcion))

    def eliminar_ultimo_historial_material(self, id_material: str, id_entrada: str) -> dict | None:
        return self._con_metricas(_repo_mat.eliminar_ultimo_historial(id_material, id_entrada))

    def eliminar_material(self, id_: str) -> bool:
        return _repo_mat.eliminar_material(id_)

    # ── Tintas (2026-12-01, ver core/repositorio_tintas.py) ──────────────
    # Lo normal es registrar a comienzos de mes lo que se gastó el anterior,
    # cuando ese reporte ya puede estar cerrado: cada movimiento recalcula los
    # reportes desde su mes (cerrados incluidos, ver
    # core.reportes_inventario.recalcular_desde).

    def listar_tintas(self) -> list[dict]:
        return [_repo_tin.con_estado(t) for t in _repo_tin.listar_tintas()]

    def obtener_tinta(self, id_: str) -> dict | None:
        return _repo_tin.con_estado(_repo_tin.obtener_tinta(id_))

    def crear_tinta(self, nombre: str, unidad: str = "litro", proveedor: str = "",
                    cantidad=None, costo_total=None, fecha=None) -> dict:
        """La tinta nueva, o {"error": mensaje}. Con `cantidad`, su primera
        compra (el stock con que entra), que necesita su costo."""
        try:
            if cantidad not in (None, "", 0):
                _repo_tin.cantidad_positiva(cantidad)
                if costo_total in (None, ""):
                    raise ValueError("Falta el costo del stock inicial.")
            t = _repo_tin.crear_tinta(nombre, unidad, proveedor)
        except ValueError as e:
            return {"error": str(e)}
        if cantidad not in (None, "", 0):
            res = self.registrar_compra_tinta(t["id"], cantidad, costo_total, fecha, proveedor, "Stock inicial")
            if isinstance(res, dict) and res.get("error"):
                _repo_tin.eliminar_tinta(t["id"])
                return res
        return self.obtener_tinta(t["id"])

    def editar_tinta(self, id_: str, nombre: str, unidad: str, proveedor: str = "") -> dict | None:
        try:
            return _repo_tin.con_estado(_repo_tin.editar_tinta(id_, nombre, unidad, proveedor))
        except ValueError as e:
            return {"error": str(e)}

    def _tras_movimiento(self, fecha) -> None:
        try:
            _reportes.recalcular_desde([_repo_tin.fecha_dma(fecha)])
        except ValueError:
            pass

    def registrar_compra_tinta(self, id_: str, cantidad, costo_total=None, fecha=None,
                               proveedor: str = "", descripcion: str = "") -> dict | None:
        try:
            t = _repo_tin.registrar_compra(id_, cantidad, costo_total, fecha, proveedor, descripcion)
        except ValueError as e:
            return {"error": str(e)}
        if t is not None and (proveedor or "").strip():
            repositorio.guardar_proveedor(proveedor.strip())
        self._tras_movimiento(fecha)
        return _repo_tin.con_estado(t)

    def registrar_consumo_tinta(self, id_: str, cantidad, fecha=None, descripcion: str = "") -> dict | None:
        try:
            t = _repo_tin.registrar_consumo(id_, cantidad, fecha, descripcion)
        except ValueError as e:
            return {"error": str(e)}
        self._tras_movimiento(fecha)
        return _repo_tin.con_estado(t)

    def eliminar_movimiento_tinta(self, id_: str, id_movimiento: str) -> dict | None:
        fecha = _repo_tin.fecha_de_movimiento(id_, id_movimiento)
        try:
            t = _repo_tin.eliminar_movimiento(id_, id_movimiento)
        except ValueError as e:
            return {"error": str(e)}
        if t is not None and fecha:
            self._tras_movimiento(fecha)
        return _repo_tin.con_estado(t)

    def eliminar_tinta(self, id_: str) -> bool:
        return _repo_tin.eliminar_tinta(id_)

    # ── Reportes mensuales ────────────────────────────────────────────────

    def abrir_reportes(self) -> list[dict]:
        """Al abrir la página de reportes: recalcula el mes en curso (y
        cierra los que terminaron, ver core.reportes_inventario.
        actualizar_reportes) y devuelve los meses que hay."""
        catalogo.refrescar()
        _reportes.actualizar_reportes()
        return _reportes.listar_reportes()

    def obtener_reporte(self, anio, mes) -> dict | None:
        return _reportes.obtener_reporte(anio, mes)
