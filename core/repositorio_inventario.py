"""
core/repositorio_inventario.py
Persistencia del módulo Inventario: rollos de tela — el único tipo de
material que se gestiona por ahora (ver core/config.py y el módulo
Inventario en menu.html; "Materiales" generales queda para más adelante).

Un JSON POR ROLLO (no una lista en un solo archivo) — mismo criterio que
OPs/Cotizaciones (core/repositorio_ops.py, core/repositorio_cotizaciones.py):
con cientos de rollos acumulándose con los años, reescribir una lista
entera en cada ajuste es lento y arriesga corromper TODO el inventario si
se corta a mitad de una escritura; con un archivo por rollo, un problema
queda acotado a ese rollo. Vive en Dropbox/SGTD/Inventario (_ruta_base),
compartido entre todas las instalaciones — mismo patrón que
core/repositorio_ops.py / core/repositorio_despachos.py.

  Activos/                  - rollos en uso, PLANA (sin AAAA/MM): son
                               pocos a la vez (se decomisionan apenas se
                               acaban) y el panel de Inventario siempre
                               los lista todos de una, así que organizar
                               por mes no aporta nada (mismo criterio que
                               JSON/Completadas/Pendiente en
                               core/repositorio_ops.py).
  Decomisionados/AAAA/MM/   - rollos decomisionados, organizados por
                               fecha de decomiso (mismo mecanismo que
                               Historial/ en OPs — ver
                               core/carpetas_mensuales.py) para no tener
                               que abrir años de archivos solo para leer
                               el inventario activo.

Migración: instalaciones de antes de este cambio tenían todo en
rollos_tela.json / rollos_tela_historial.json (una lista JSON única) en
Dropbox/SGTD/Conf. migrar_formato_viejo() los parte en un archivo por
rollo la primera vez que corre esta versión, y renombra los .json viejos
a .json.migrado en vez de borrarlos (por las dudas). No se llama sola
desde ningún read/write de este módulo — la llama ui/api_app.py una vez
al arrancar la app (mismo criterio que cualquier migración de formato:
un punto de entrada explícito, no un efecto secundario escondido en una
función de lectura).
"""

import json
import uuid
from datetime import datetime
from pathlib import Path

from core.rutas import DATOS, CONF as _CONF_DIR, _detectar_dropbox
from core import carpetas_mensuales as cm
from core import config as _config

_CAMPO_FECHA_DECOMISO = "fecha_decomiso"

# Rutas del formato viejo (lista única) — solo las usa migrar_formato_viejo().
ROLLOS_PATH_VIEJO    = _CONF_DIR / "rollos_tela.json"
HISTORIAL_PATH_VIEJO = _CONF_DIR / "rollos_tela_historial.json"


def _hoy_dma() -> str:
    return datetime.now().strftime("%d/%m/%Y")


def _inventario_habilitado() -> bool:
    """True salvo que core.config.MODULOS_HABILITADOS["inventario"] esté
    en False — pedido de Bruno (2026-09-16), pensando en sacar un release
    con Inventario todavía pausado (ver core/config.py): las
    integraciones de rollos que cruzan a Cotizaciones/OPs (bloqueo de
    aprobación por stock, consumo automático al aprobar, el precio de
    materiales que pisa el catálogo — ver core.repositorio_materiales.
    estructuras_legado_valores_efectivos) tienen que quedar COMPLETAMENTE
    inertes mientras el módulo esté apagado. Si no, con Inventario recién
    arrancando (o sin ningún rollo cargado todavía), cualquier cotización
    se bloquearía sola por "falta de stock" (0 de todo) — aprobar dejaría
    de funcionar para toda la app, no solo para Inventario.

    Se chequea ACÁ ADENTRO de cada función que cruza de módulo (no solo
    del lado de quien llama, ni solo en la UI) para que quede a prueba de
    olvidos: cualquier caller nuevo que aparezca más adelante hereda la
    protección gratis."""
    return _config.MODULOS_HABILITADOS.get("inventario", True)


def _ruta_base() -> Path:
    dropbox = _detectar_dropbox()
    if dropbox:
        return dropbox / "SGTD" / "Inventario"
    return DATOS / "Inventario"


def carpeta_activos() -> Path:
    p = _ruta_base() / "Activos"
    p.mkdir(parents=True, exist_ok=True)
    return p


def carpeta_decomisionados() -> Path:
    p = _ruta_base() / "Decomisionados"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _leer_rollo(ruta: Path) -> dict | None:
    try:
        r = json.loads(ruta.read_text(encoding="utf-8"))
    except Exception:
        return None
    # Defaults para rollos guardados antes de que existieran estos campos
    # (precio_compra/valor/proveedor/estado, ver crear_rollo) — a
    # diferencia del backfill de "fecha" (ver listar_rollos), acá NO se
    # inventa un valor retroactivo (ej. "valor" queda None, no una
    # adivinanza del catálogo): eso solo tiene sentido como sugerencia al
    # CREAR un rollo nuevo (ver valor_sugerido_textil), no como verdad
    # histórica de uno que ya existía.
    r.setdefault("precio_compra", 0.0)
    r.setdefault("valor", None)
    r.setdefault("proveedor", "")
    r.setdefault("estado", "activo")
    return r


def _escribir_rollo(carpeta: Path, rollo: dict) -> Path:
    destino = carpeta / f"{rollo['id']}.json"
    destino.write_text(json.dumps(rollo, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino


def migrar_formato_viejo() -> None:
    """Parte rollos_tela.json / rollos_tela_historial.json (formato de
    antes, ver docstring del módulo) en un archivo por rollo dentro de
    Activos/ y Decomisionados/AAAA/MM/. Segura de llamar siempre: una vez
    migrado, el archivo viejo queda renombrado a .json.migrado y esta
    función no vuelve a encontrar nada que migrar."""
    if ROLLOS_PATH_VIEJO.exists():
        try:
            rollos = json.loads(ROLLOS_PATH_VIEJO.read_text(encoding="utf-8"))
        except Exception:
            rollos = []
        for r in rollos:
            if r.get("id"):
                _escribir_rollo(carpeta_activos(), r)
        ROLLOS_PATH_VIEJO.replace(ROLLOS_PATH_VIEJO.with_name(ROLLOS_PATH_VIEJO.name + ".migrado"))

    if HISTORIAL_PATH_VIEJO.exists():
        try:
            historial = json.loads(HISTORIAL_PATH_VIEJO.read_text(encoding="utf-8"))
        except Exception:
            historial = []
        for r in historial:
            if r.get("id"):
                anio, mes = cm.anio_mes(r, _CAMPO_FECHA_DECOMISO)
                destino = cm.subcarpeta_mes(carpeta_decomisionados(), anio, mes)
                _escribir_rollo(destino, r)
        HISTORIAL_PATH_VIEJO.replace(HISTORIAL_PATH_VIEJO.with_name(HISTORIAL_PATH_VIEJO.name + ".migrado"))


def listar_rollos() -> list[dict]:
    """Todos los rollos activos, el más nuevo primero (mismo criterio que
    cotizaciones/OPs en el menú: ordenar por ID descendente)."""
    rollos = []
    for archivo in carpeta_activos().glob("*.json"):
        r = _leer_rollo(archivo)
        if r is None:
            continue
        # Backfill de "fecha" para rollos guardados antes de que existiera
        # el campo (mismo criterio que core.repositorio.cargar_direcciones
        # con "id"): se completa la primera vez que se leen y se guarda,
        # no hace falta una migración aparte. Hoy es la mejor fecha
        # disponible para un rollo que nunca la tuvo.
        if not r.get("fecha"):
            r["fecha"] = _hoy_dma()
            _escribir_rollo(carpeta_activos(), r)
        rollos.append(r)
    return sorted(rollos, key=lambda r: r.get("id", ""), reverse=True)


def obtener_rollo(id_: str) -> dict | None:
    return _leer_rollo(carpeta_activos() / f"{id_}.json")


def listar_decomisionados() -> list[dict]:
    """Todos los rollos decomisionados, de todos los meses. Abre años de
    archivos, así que es solo para lo que de verdad necesita la historia
    completa (los reportes mensuales, ver core.reportes_inventario), nunca
    para el panel de Inventario."""
    rollos = (_leer_rollo(archivo) for archivo in carpeta_decomisionados().rglob("*.json"))
    return [r for r in rollos if r is not None]


ID_MAXIMO = 9999


def _ids_usados() -> set[int]:
    """Los IDs de todos los rollos que existen o existieron — se derivan de
    los nombres de archivo (Activos/ Y Decomisionados/, para que un ID nunca
    se reuse aunque el rollo original ya se haya decomisionado) en vez de
    llevar un contador aparte (mismo espíritu que
    core.repositorio_despachos.siguiente_numero_guia)."""
    usados = set()
    for carpeta in (carpeta_activos(), carpeta_decomisionados()):
        for archivo in carpeta.rglob("*.json"):
            try:
                usados.add(int(archivo.stem))
            except ValueError:
                continue
    return usados


#: Desde acá, los números son de rollos que no traían uno propio (los "NN" de
#: la planilla de noviembre, cargados desde el 9001; Bruno, 2026-12-08): no
#: cuentan para el siguiente automático, que sigue la numeración de siempre.
ID_RESERVADO_DESDE = 9000


def siguiente_id() -> str:
    """4 dígitos, con ceros a la izquierda, siguiente al mayor ID que haya
    existido, sin contar los reservados (ver ID_RESERVADO_DESDE). Empieza en
    "0001". A mano se puede elegir cualquiera libre (ver validar_id)."""
    normales = [n for n in _ids_usados() if n < ID_RESERVADO_DESDE]
    return f"{max(normales, default=0) + 1:04d}"


def validar_id(texto) -> tuple[str | None, str | None]:
    """El número que se eligió a mano para un rollo nuevo (pedido de Bruno,
    2026-11-04: p. ej. el de la etiqueta del rollo). ("0042", None) si se
    puede usar, o (None, mensaje). No se repite ninguno que exista o haya
    existido (ver _ids_usados)."""
    t = str(texto or "").strip().lstrip("#")
    if not (t.isascii() and t.isdigit()) or not 0 < int(t) <= ID_MAXIMO:
        return None, f"Tiene que ser un número entre 1 y {ID_MAXIMO}."
    id_ = f"{int(t):04d}"
    if int(t) in _ids_usados():
        if (carpeta_activos() / f"{id_}.json").exists():
            return None, f"Ya existe el rollo #{id_}."
        return None, f"El #{id_} fue de un rollo decomisionado: los números no se vuelven a usar."
    return id_, None


def _es_del_mes_en_curso(fecha_dma: str) -> bool:
    """Si una fecha dd/mm/aaaa cae en el mes calendario en curso."""
    hoy = datetime.now()
    try:
        fecha = datetime.strptime(fecha_dma or "", "%d/%m/%Y")
    except (ValueError, TypeError):
        return False
    return fecha.year == hoy.year and fecha.month == hoy.month


def _precio_compra(r: dict) -> float | None:
    """Lo que se pagó por el rollo, o None si no se cargó. crear_rollo guarda 0.0
    cuando el campo viene vacío (es opcional en el formulario), así que 0 acá
    significa "no se sabe", no "salió gratis" — mismo criterio que ya usa la
    columna Origen de la tabla. Importa: con un costo de 0 inventado, la ganancia
    por metro saldría igual al precio de venta entero."""
    precio = r.get("precio_compra")
    if precio is None:
        return None
    try:
        precio = float(precio)
    except (TypeError, ValueError):
        return None
    return precio if precio > 0 else None


def costo_unitario_rollo(r: dict) -> float | None:
    """Lo que costó UN metro de este rollo: precio_compra / metros_iniciales.

    A diferencia de un material —que es una bodega con un promedio ponderado
    móvil de muchas compras, ver core.repositorio_materiales— un rollo es un
    LOTE con una sola compra, así que su costo por metro es exacto y no hay
    promedio que calcular. None si no se cargó el precio de compra: sin él no se
    sabe qué costó, y suponer 0 daría una ganancia inventada."""
    precio = _precio_compra(r)
    iniciales = r.get("metros_iniciales") or 0.0
    if precio is None or iniciales <= 0:
        return None
    return round(precio / float(iniciales), 4)


def _metros_gastados(r: dict) -> float:
    """Metros que salieron de este rollo: iniciales − restantes. Nunca negativo
    (ajustar_restante sube "iniciales" si el restante lo supera, así que esto no
    debería pasar, pero una resta de stock no puede dar un gasto negativo)."""
    return max((r.get("metros_iniciales") or 0.0) - (r.get("metros_restantes") or 0.0), 0.0)


def _metros_consumidos_del_mes(r: dict) -> float:
    """Metros descontados por consumo de OP durante el mes en curso — de los
    registros tipo="consumo" (ver _agregar_registro). Los ajustes manuales no
    cuentan: no son una venta."""
    total = 0.0
    for u in r.get("usos", []):
        if u.get("tipo") != "consumo" or not _es_del_mes_en_curso(u.get("fecha", "")):
            continue
        total += (u.get("metros_restantes_anterior", 0.0) - u.get("metros_restantes_nuevo", 0.0))
    return max(round(total, 3), 0.0)


def metricas_rollo(r: dict) -> dict:
    """Las mismas 9 cifras que muestra la tabla de materiales no textiles (ver
    core.repositorio_materiales.metricas_material), para un rollo — pedido de
    Bruno (2026-10-01): las dos tablas de Inventario tienen que leerse igual.

    Las diferencias vienen de que un rollo es un LOTE y un material una bodega:
      - "gasto_unitario" es exacto (una sola compra, ver costo_unitario_rollo),
        no un promedio ponderado.
      - "gasto_total" es el precio de compra del rollo, y "gasto_mes" ese mismo
        monto solo si el rollo se compró este mes (decisión de Bruno) — en un
        rollo viejo queda en 0, que es la verdad: ese mes no se gastó nada en él.
      - lo vendido y las ganancias se DERIVAN de los metros que salieron
        (decisión de Bruno), no de un precio grabado en cada consumo como en los
        materiales: un rollo tiene un solo costo por metro, así que alcanza con
        multiplicar. La contra, asumida: cambiar el valor revaloriza también lo
        ya vendido.

    Las unitarias son None cuando falta el dato con el que se calculan (nunca 0):
    sin precio de compra cargado no hay un costo de $0, hay un costo que no se
    sabe — y la UI lo muestra distinto ("—" en vez de "$0")."""
    valor = r.get("valor")
    costo = costo_unitario_rollo(r)
    precio_compra = _precio_compra(r)
    gastados = _metros_gastados(r)
    restantes = r.get("metros_restantes") or 0.0
    margen = None if (valor is None or costo is None) else float(valor) - costo
    # Sin precio de compra cargado, el gasto del mes y el total son None, no 0:
    # el rollo costó algo, solo que no se sabe cuánto. Con precio cargado y
    # comprado otro mes, el del mes SÍ es 0 — ese mes no se gastó nada en él.
    return {
        "gasto_unitario":    costo,
        "gasto_mes":         None if precio_compra is None else (
                                 round(precio_compra, 2)
                                 if _es_del_mes_en_curso(r.get("fecha", "")) else 0.0),
        "gasto_total":       None if precio_compra is None else round(precio_compra, 2),
        "valor_unitario":    valor,
        "valor_restante":    None if valor is None else round(float(valor) * restantes, 2),
        "valor_vendido":     None if valor is None else round(float(valor) * gastados, 2),
        "ganancia_unitaria": None if margen is None else round(margen, 2),
        "ganancia_mes":      None if margen is None else round(margen * _metros_consumidos_del_mes(r), 2),
        "ganancia_total":    None if margen is None else round(margen * gastados, 2),
    }


def valor_sugerido_textil(nombre_textil: str) -> float | None:
    """Valor por ML/M² sugerido para un rollo NUEVO de `nombre_textil` —
    pedido de Bruno (2026-09-03): por defecto toma el valor del rollo MÁS
    RECIENTE que exista de ese mismo textil (entre los activos; el ID más
    alto, que es el más nuevo), y si no hay ninguno todavía, el valor ya
    cargado en el catálogo (recursos/textiles.json, core.repositorio.
    TEXTILES_VALORES) — mismo precio que se factura al cliente, la mejor
    estimación disponible para un textil que recién se compra por primera
    vez. None si no hay ni rollo previo ni catálogo (el formulario lo deja
    en blanco, no inventa un 0).

    "El catálogo" ahora es el valor fijo de Configuración › Textiles (ver
    core.precios_textiles), que arranca con el de recursos/textiles.json."""
    from core.precios_textiles import valor_fijo

    nombre_textil = nombre_textil.strip()
    candidatos = [r for r in listar_rollos()
                  if r.get("nombre_textil") == nombre_textil and r.get("valor") is not None]
    if candidatos:
        return max(candidatos, key=lambda r: r.get("id", "")).get("valor")
    return valor_fijo(nombre_textil)


def ancho_rollo(r: dict) -> float | None:
    """El ancho de un rollo es el de su textil en Configuración › Textiles
    (pedido de Bruno, 2026-11-04): un mismo textil con dos anchos son dos
    textiles, que se distinguen en el nombre ("Mesh mate 160" y "Mesh mate
    180"). Ya no se guarda en el rollo. Uno con un textil que no está en el
    catálogo (los de la planilla que todavía tienen el nombre de allá) usa el
    que traía guardado, si tiene. None si no hay ninguno."""
    from core.repositorio import TEXTILES_ANCHOS   # con los nombres anteriores de los renombrados

    ancho = TEXTILES_ANCHOS.get(r.get("nombre_textil", ""))
    return ancho or r.get("ancho") or None


def crear_rollo(
    nombre_textil: str, metros_restantes: float,
    precio_compra: float = 0.0, valor: float | None = None, proveedor: str = "",
    id_: str | None = None,
) -> dict:
    """`id_`: el número elegido a mano (ver validar_id; ValueError si no se
    puede usar). Sin él, el siguiente (ver siguiente_id). El ancho no se
    guarda: es el del textil (ver ancho_rollo).

    metros_iniciales YA NO lo ingresa el usuario (pedido de Bruno,
    2026-09-03: antes se podía cargar un rollo "usado" con menos metros
    iniciales que restantes, algo que en la práctica nunca se usaba bien y
    generaba confusión) — un rollo SIEMPRE entra al sistema completo:
    iniciales = restantes al momento de crearlo, sin excepción.

    `valor` (precio por ML/M² que se cobra) es opcional: si no se informa,
    se autocompleta con valor_sugerido_textil (ver esa función) — mismo
    espíritu que antes tenía metros_iniciales, un dato que casi siempre es
    "el mismo de la última vez" y no vale la pena tipear de nuevo.
    `precio_compra` (lo que pagó la empresa por el rollo) y `proveedor`
    son puramente informativos, no entran en ningún cálculo de stock/
    consumo — quedan en 0.0/"" si no se informan."""
    if id_ in (None, ""):
        id_ = siguiente_id()
    else:
        id_, error = validar_id(id_)
        if error:
            raise ValueError(error)
    metros_restantes = float(metros_restantes)
    if valor is None:
        valor = valor_sugerido_textil(nombre_textil)
    nuevo = {
        "id":               id_,
        "nombre_textil":    nombre_textil.strip(),
        "metros_iniciales": metros_restantes,
        "metros_restantes": metros_restantes,
        "fecha":            _hoy_dma(),
        "precio_compra":    float(precio_compra) if precio_compra else 0.0,
        "valor":            float(valor) if valor is not None else None,
        "proveedor":        (proveedor or "").strip(),
        "estado":           "activo",
        "usos":             [],
    }
    _escribir_rollo(carpeta_activos(), nuevo)
    return nuevo


def editar_rollo(
    id_: str, nombre_textil: str,
    precio_compra: float = 0.0, valor: float | None = None, proveedor: str = "",
    nuevo_id: str | None = None,
) -> dict | None:
    """nombre_textil/precio_compra/valor/proveedor son editables después de
    creado — metros_iniciales/restantes se manejan aparte (ver
    ajustar_restante) y Estado tiene su propio toggle (ver
    cambiar_estado_rollo), para que ninguno de los dos se pise sin dejar
    rastro por acá. El ancho es el del textil (ver ancho_rollo).

    `nuevo_id`: otro número para el rollo (pedido de Bruno, 2026-11-26), con
    las reglas de un número elegido a mano (ver validar_id; ValueError si no
    se puede usar, y entonces no se cambia nada). Ver _renumerar."""
    from core.repositorio import TEXTILES_ANCHOS

    r = obtener_rollo(id_)
    if r is None:
        return None
    nuevo_id = _normalizar_id(nuevo_id)
    if nuevo_id and nuevo_id != r["id"]:
        nuevo_id, error = validar_id(nuevo_id)
        if error:
            raise ValueError(error)
    else:
        nuevo_id = None
    r["nombre_textil"] = nombre_textil.strip()
    # El que traía guardado (de antes de 2026-11-04) sobra apenas su textil
    # tiene ancho en el catálogo.
    if TEXTILES_ANCHOS.get(r["nombre_textil"]):
        r.pop("ancho", None)
    r["precio_compra"] = float(precio_compra) if precio_compra else 0.0
    _fijar_valor(r, float(valor) if valor is not None else None)
    r["proveedor"] = (proveedor or "").strip()
    if nuevo_id:
        _renumerar(r, nuevo_id)
    else:
        _escribir_rollo(carpeta_activos(), r)
    return r


def _normalizar_id(texto) -> str | None:
    """"42", "#0042" → "0042"; vacío o no numérico → None (lo rechaza validar_id)."""
    t = str(texto or "").strip().lstrip("#")
    if not t:
        return None
    return f"{int(t):04d}" if t.isascii() and t.isdigit() else t


def _renumerar(r: dict, nuevo_id: str) -> None:
    """Le pone a `r` (activo) el número `nuevo_id`, ya validado: guarda el
    archivo con el nombre nuevo y borra el viejo. El número viejo queda libre
    (ningún rollo lo tiene) y el siguiente automático sigue siendo el mayor +
    1 (ver siguiente_id). Queda una entrada tipo="numero" en el historial, que
    no se deshace (para volver, se edita el número otra vez).

    Las OPs que todavía se están haciendo (JSON/, Pendiente/, Completadas/)
    guardan en RollosUsados el número del rollo que les toca: se les cambia,
    para que la OP y el panel de producción digan el número que tiene el rollo
    ahora. Las del historial quedan como estaban: son historia. Los consumos
    van en el propio rollo y se revierten por número de OP (ver
    revertir_consumo_op), así que no dependen del número del rollo."""
    viejo = r["id"]
    restantes = r.get("metros_restantes", 0.0)
    _agregar_registro(r, tipo="numero", anterior=restantes, nuevo=restantes,
                      descripcion=f"#{viejo} → #{nuevo_id}", id_anterior=viejo, id_nuevo=nuevo_id)
    r["id"] = nuevo_id
    _escribir_rollo(carpeta_activos(), r)
    (carpeta_activos() / f"{viejo}.json").unlink(missing_ok=True)
    _renumerar_en_ops(viejo, nuevo_id)


def _renumerar_en_ops(viejo: str, nuevo: str) -> int:
    """Cambia `viejo` por `nuevo` en RollosUsados de las OPs que no están en
    el historial. Devuelve cuántas OPs cambió."""
    from core import repositorio_ops

    cambiadas = 0
    for carpeta in (repositorio_ops.carpeta_json(), repositorio_ops.carpeta_pendiente(),
                    repositorio_ops.carpeta_completadas()):
        for archivo in carpeta.glob("*.json"):
            try:
                datos = json.loads(archivo.read_text(encoding="utf-8"))
            except Exception:
                continue
            cambio = False
            for producto in datos.get("productos") or []:
                for usado in producto.get("RollosUsados") or []:
                    if isinstance(usado, dict) and usado.get("id") == viejo:
                        usado["id"] = nuevo
                        cambio = True
            if cambio:
                archivo.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
                cambiadas += 1
    return cambiadas


def _fijar_valor(r: dict, nuevo: float | None, descripcion: str = "") -> bool:
    """Cambia el valor de venta por metro de `r` dejando una entrada
    tipo="precio" en su historial — punto único por donde pasa cualquier
    cambio de valor (editar_rollo, fijar_valor_rollos), mismo criterio que
    core.repositorio_materiales._fijar_valor_venta. Con eso los reportes
    mensuales (core.reportes_inventario) saben cuánto valía el rollo el
    último día de un mes pasado. No escribe el archivo. Si el valor no
    cambia no registra nada y devuelve False."""
    anterior = r.get("valor")
    if anterior == nuevo or (anterior is not None and nuevo is not None and float(anterior) == float(nuevo)):
        return False
    r["valor"] = nuevo
    restantes = r.get("metros_restantes", 0.0)
    _agregar_registro(r, tipo="precio", anterior=restantes, nuevo=restantes, descripcion=descripcion,
                      valor_anterior=anterior, valor_nuevo=nuevo)
    return True


def fijar_valor_rollos(nombre_textil: str, valor: float) -> int:
    """Pone el mismo valor de venta por metro a TODOS los rollos de
    `nombre_textil` que no están decomisionados (activos e inactivos) —
    pedido de Bruno (2026-10-22), la acción "Cambiar el valor de todos los
    rollos" de Configuración › Textiles. Cada rollo sigue teniendo su propio
    valor: esto solo los iguala de una vez. Devuelve cuántos cambió."""
    valor = float(valor)
    if valor <= 0:
        raise ValueError("El valor tiene que ser mayor que 0.")
    cambiados = 0
    for r in listar_rollos():
        if r.get("nombre_textil") != nombre_textil:
            continue
        if _fijar_valor(r, valor, "Valor de todos los rollos, desde Configuración › Textiles"):
            _escribir_rollo(carpeta_activos(), r)
            cambiados += 1
    return cambiados


def renombrar_textil_rollos(viejo: str, nuevo: str) -> int:
    """Pasa al nombre `nuevo` los rollos sin decomisionar de `viejo` — al
    renombrar un textil en Configuración (ver core.catalogo.editar_textil).
    Los decomisionados quedan como estaban: son historia. Devuelve cuántos."""
    cambiados = 0
    for r in listar_rollos():
        if r.get("nombre_textil") == viejo:
            r["nombre_textil"] = nuevo
            _escribir_rollo(carpeta_activos(), r)
            cambiados += 1
    return cambiados


def resumen_valores_por_textil() -> dict[str, dict]:
    """{textil: {"rollos", "sin_valor", "minimo", "maximo"}} de los rollos sin
    decomisionar — lo que muestra Configuración › Textiles junto a cada textil
    que se cobra por rollo."""
    resumen: dict[str, dict] = {}
    for r in listar_rollos():
        t = resumen.setdefault(r.get("nombre_textil", ""), {"rollos": 0, "sin_valor": 0, "minimo": None, "maximo": None})
        t["rollos"] += 1
        valor = r.get("valor")
        if valor is None:
            t["sin_valor"] += 1
            continue
        t["minimo"] = valor if t["minimo"] is None else min(t["minimo"], valor)
        t["maximo"] = valor if t["maximo"] is None else max(t["maximo"], valor)
    return resumen


def cambiar_estado_rollo(id_: str, activo: bool) -> dict | None:
    """Activa/inactiva un rollo a mano (switch "Estado" de la tabla de
    Inventario) — pedido de Bruno (2026-09-03): un rollo inactivo sigue
    existiendo y viéndose en la tabla tal cual, pero calcular_faltantes/
    consumir_para_op lo tratan como si no tuviera stock (ver
    stock_por_textil/consumir_para_op) — sirve para tela reservada,
    dañada, o que por el motivo que sea no se quiere que se elija todavía,
    sin tener que decomisionarla (eso sí es definitivo, esto no: se puede
    reactivar en cualquier momento). Devuelve el rollo actualizado, o None
    si no existe."""
    r = obtener_rollo(id_)
    if r is None:
        return None
    r["estado"] = "activo" if activo else "inactivo"
    _escribir_rollo(carpeta_activos(), r)
    return r


def decomisionar_rollo(id_: str) -> bool:
    """"Decomisionar" (botón 🗑 de la tabla de rollos, panel de Inventario
    en menu.html) — un rollo agotado o demasiado flaco para que alguien lo
    elija a mano no se borra sin dejar rastro: sale de Activos/ y su
    registro completo (con todo su historial de usos) queda archivado en
    Decomisionados/AAAA/MM/ (mes según la fecha de decomiso), con la fecha
    del decomiso. Devuelve True si encontró y movió algo."""
    origen = carpeta_activos() / f"{id_}.json"
    objetivo = _leer_rollo(origen)
    if objetivo is None:
        return False
    origen.unlink()

    objetivo["fecha_decomiso"] = _hoy_dma()
    anio, mes = cm.anio_mes(objetivo, _CAMPO_FECHA_DECOMISO)
    destino = cm.subcarpeta_mes(carpeta_decomisionados(), anio, mes)
    _escribir_rollo(destino, objetivo)
    return True


def _agregar_registro(
    r: dict, *, tipo: str, anterior: float, nuevo: float, descripcion: str,
    numero_op=None, cliente: str | None = None, tema: str | None = None, obs: str | None = None,
    estado_nuevo: str | None = None, valor_venta: float | None = None,
    valor_anterior: float | None = None, valor_nuevo: float | None = None,
    cobrado: dict | None = None, id_anterior: str | None = None, id_nuevo: str | None = None,
) -> None:
    """Un solo formato de entrada para TODO lo que le pasa a un rollo —
    ajuste manual de cantidad, consumo automático o cambio de Activo/
    Inactivo con motivo (ver ajustar_restante/consumir_para_op/
    ajustar_estado): guarda el valor de ANTES y DESPUÉS (no un delta),
    para poder revisarlo más tarde sin ambigüedad y para poder deshacer
    la entrada más reciente (ver eliminar_ajuste).

    numero_op/cliente/tema/obs SOLO se guardan para tipo="consumo" (pedido
    de Bruno, 2026-09-04, pantalla ver-rollo.html: cada consumo tiene que
    poder mostrar a qué OP/cliente/tema perteneció) — se copian tal cual
    al momento del consumo, no se recalculan después: la OP puede moverse
    de carpeta (JSON → Completadas → Historial) o incluso borrarse, y el
    registro del rollo tiene que seguir siendo legible igual, sin depender
    de que esa OP todavía exista en algún lado.

    estado_nuevo SOLO se guarda para tipo="activacion" (pedido de Bruno,
    2026-09-08, switch "Activación" del diálogo "Ajustar" en menu.html):
    metros_restantes no cambia con este tipo (anterior == nuevo), así que
    sin este campo la entrada no diría si fue una activación o una
    desactivación.

    valor_venta (tipo="consumo") es el valor por metro del rollo en el
    momento del consumo, y valor_anterior/valor_nuevo (tipo="precio") el
    cambio de valor — pedido de Bruno (2026-10-24): el reporte mensual
    valoriza lo usado con lo que valía cuando se vendió, y lo restante con
    lo que valía al cerrar el mes. Las dos cosas no cambian los metros.

    cobrado (tipo="consumo") es lo que cobró la cotización por la tela que
    salió de este rollo, con y sin IVA y descuento (desde 2026-10-26, ver
    core.lista_precios.cobros_por_producto): el reporte lo cuenta como
    vendido en vez de metros × valor del rollo."""
    entrada = {
        "id":                        uuid.uuid4().hex,
        "fecha":                     _hoy_dma(),
        "tipo":                      tipo,  # "ajuste" (manual) | "consumo" (aprobar cotización) | "activacion" (Activo/Inactivo con motivo) | "precio" (cambio de valor)
        "metros_restantes_anterior": anterior,
        "metros_restantes_nuevo":    nuevo,
        "descripcion":               descripcion.strip(),
    }
    if tipo == "consumo":
        entrada["numero_op"] = numero_op
        entrada["cliente"] = (cliente or "").strip()
        entrada["tema"] = (tema or "").strip()
        entrada["obs"] = (obs or "").strip()
        entrada["valor_venta"] = float(valor_venta) if valor_venta is not None else None
        if cobrado is not None:
            entrada["cobrado"] = dict(cobrado)
    if tipo == "activacion":
        entrada["estado_nuevo"] = estado_nuevo
    if tipo == "precio":
        entrada["valor_anterior"] = float(valor_anterior) if valor_anterior is not None else None
        entrada["valor_nuevo"] = float(valor_nuevo) if valor_nuevo is not None else None
    if tipo == "numero":
        entrada["id_anterior"] = id_anterior
        entrada["id_nuevo"] = id_nuevo
    r.setdefault("usos", []).append(entrada)


def ajustar_restante(id_: str, nuevo_restante: float, descripcion: str = "") -> dict | None:
    """Corrección manual del stock de un rollo (diálogo 'Ajustar cantidad'
    del panel de Inventario, menu.html) — a diferencia del consumo
    automático (ver consumir_para_op), acá el usuario pone DIRECTO la
    cantidad que corresponde, no un delta a descontar: sirve tanto para
    corregir un error de carga como cualquier ajuste que no venga de
    aprobar una cotización. Si el nuevo valor supera metros_iniciales, ese
    también sube — así la barra de stock nunca muestra más de 100%;
    "iniciales" pasa a ser, de hecho, lo más grande que
    se supo que tuvo este rollo. Queda registrado en 'usos' SIEMPRE (no
    solo si baja), para poder revisarlo después. Devuelve el rollo
    actualizado, o None si no existe."""
    r = obtener_rollo(id_)
    if r is None:
        return None
    anterior = r.get("metros_restantes", 0.0)
    nuevo_restante = round(float(nuevo_restante), 3)
    r["metros_restantes"] = nuevo_restante
    if nuevo_restante > r.get("metros_iniciales", 0.0):
        r["metros_iniciales"] = nuevo_restante
    _agregar_registro(r, tipo="ajuste", anterior=anterior, nuevo=nuevo_restante, descripcion=descripcion)
    _escribir_rollo(carpeta_activos(), r)
    return r


def ajustar_estado(id_: str, activo: bool, descripcion: str = "") -> dict | None:
    """Activa/inactiva un rollo CON motivo, registrado en 'usos' (switch
    "Activación" del diálogo "Ajustar cantidad" en menu.html, pedido de
    Bruno 2026-09-08) — a diferencia de cambiar_estado_rollo (el switch
    rápido de la fila de la tabla, que no deja rastro), este queda en el
    historial del rollo con tipo="activacion" para poder ver más tarde
    cuándo y por qué se activó/desactivó (ver ver-rollo.html). metros_
    restantes no cambia: se registra igual (anterior == nuevo) para
    mantener el mismo formato de entrada que ajustes/consumos. Devuelve el
    rollo actualizado, o None si no existe."""
    r = obtener_rollo(id_)
    if r is None:
        return None
    nuevo_estado = "activo" if activo else "inactivo"
    r["estado"] = nuevo_estado
    restantes = r.get("metros_restantes", 0.0)
    _agregar_registro(
        r, tipo="activacion", anterior=restantes, nuevo=restantes,
        descripcion=descripcion, estado_nuevo=nuevo_estado,
    )
    _escribir_rollo(carpeta_activos(), r)
    return r


def eliminar_ajuste(id_rollo: str, id_ajuste: str) -> dict | None:
    """Deshace un ajuste/consumo/activación cargado por error — solo tiene
    sentido sobre la entrada MÁS RECIENTE (usos[-1]): cada entrada nueva
    guarda el restante de ANTES relativo a la que le sigue, así que
    deshacer una del medio dejaría el resto del historial apuntando a un
    valor que ya no es real. Si `id_ajuste` no es la más reciente, no hace
    nada y devuelve None (el diálogo solo ofrece deshacer en la fila de
    arriba).

    Para tipo="activacion" metros_restantes no cambia (ver
    _agregar_registro), pero el Estado del rollo sí — como la entrada
    solo guarda a QUÉ estado pasó (estado_nuevo), no de cuál venía, y una
    activación siempre alterna entre los dos únicos estados posibles,
    deshacerla es simplemente volver al contrario."""
    r = obtener_rollo(id_rollo)
    if r is None:
        return None
    usos = r.get("usos", [])
    if not usos or usos[-1].get("id") != id_ajuste:
        return None
    if usos[-1].get("tipo") == "numero":   # un cambio de número no se deshace (ver _renumerar)
        return None
    objetivo = usos.pop()
    r["metros_restantes"] = objetivo.get("metros_restantes_anterior", r.get("metros_restantes", 0.0))
    if objetivo.get("tipo") == "activacion":
        r["estado"] = "inactivo" if objetivo.get("estado_nuevo") == "activo" else "activo"
    if objetivo.get("tipo") == "precio":
        r["valor"] = objetivo.get("valor_anterior")
    _escribir_rollo(carpeta_activos(), r)
    return r


# ══════════════════════════════════════════════════════════════════════════════
# Suficiencia de stock para una cotización y consumo automático al aprobarla
# — ver ui/api_cotizacion.py::verificar_materiales (aviso en nueva-cotizacion.
# html) y ui/dialogo_aprobar.py (bloquea/consume al aprobar). "Metros" acá
# siempre son metros LINEALES de rollo (lo que trackea un rollo), no área.
# ══════════════════════════════════════════════════════════════════════════════

# Cada vez que la máquina de impresión imprime un producto, gasta ~1 m
# lineal extra de tela (además del ML/M² real del producto) para mantener
# la tensión del rollo — pedido directo de Bruno (2026-09-03): un rollo de
# 7 m NO alcanza para un producto que necesita 7 ML reales, hacen falta 8.
# Es POR PRODUCTO (no una vez por textil/OP): cada producto es una pasada
# de máquina separada, aunque comparta textil con otro de la misma OP —
# a propósito distinto del piso mínimo de facturación de core/precios.py
# (ese sí se agrupa por textil), porque acá no se está cobrando de más,
# se está reservando la tela que la máquina va a gastar de verdad.
MARGEN_TENSION_ML = 1.0


def _metros_lineales(producto_interno: dict, con_margen: bool = True) -> tuple[str, float]:
    """(nombre_textil, metros lineales de rollo que consume) de un
    producto interno de cotización (ver ui/api_cotizacion.py::
    _producto_a_interno / core.repositorio_cotizaciones.producto_desde_json).
    Backlight factura en ÁREA (m², ver core/precios.py::costo_producto) —
    acá se convierte a metros lineales dividiendo por el ancho de catálogo
    del textil (recursos/textiles.json): un metro de rollo entero, a lo
    ancho. Sin ese ancho en el catálogo no hay forma de convertir —
    devuelve 0 en vez de reventar (no bloquea la aprobación por un textil
    que ni siquiera está en el catálogo).

    Incluye MARGEN_TENSION_ML (ver docstring de la constante) sobre el ML/M²
    real del producto — pero solo si el producto de verdad va a pasar por
    la máquina (metros > 0); un producto sin textil o sin ancho de catálogo
    no imprime nada, así que no le suma margen a lo que ya es 0.

    `con_margen=False` devuelve el ML real, sin ese margen — pedido de
    Bruno (2026-09-27): core.repositorio_materiales reusa esta misma
    conversión para las fórmulas de consumo de materiales no textiles
    (metro_lineal_directo/metro_lineal_salto), donde el margen de tensión
    de LA TELA no aplica (un adhesivo o un ojal no se gasta de más por
    cómo la impresora sostiene el rollo)."""
    from core.catalogo import nombre_textil
    from core.precios import costo_producto
    from core.repositorio import TEXTILES_ANCHOS

    es_backlight = "tela" in producto_interno
    textil = (producto_interno.get("tela" if es_backlight else "textil") or "").strip()
    if not textil:
        return "", 0.0
    # Con el nombre actual: una cotización vieja puede traer el de antes de
    # renombrarlo, y los rollos ya tienen el nuevo (ver core.catalogo).
    textil = nombre_textil(textil)
    resultado = costo_producto(producto_interno)
    if es_backlight:
        ancho_tela = TEXTILES_ANCHOS.get(textil)
        metros = resultado["ml_o_area"] / ancho_tela if ancho_tela else 0.0
    else:
        metros = resultado["ml_o_area"]
    if con_margen and metros > 0:
        metros += MARGEN_TENSION_ML
    return textil, metros


def imprime_afuera(producto_interno: dict) -> bool:
    """Si el producto se imprime fuera de la oficina (switch "Impresión
    externa" del cotizador; pedido de Bruno, 2026-12-09). Se cobra igual,
    con el valor fijo del textil (ver core.precios_textiles.valorizador),
    pero su tela no sale de ningún rollo: no se pide stock, no se descuenta
    y no aparece en los reportes. Los materiales que gasta (caja, perfiles,
    luces) sí se descuentan: esos se arman en la oficina."""
    return bool(producto_interno.get("impresion_externa"))


def _metros_de_rollo(producto_interno: dict) -> tuple[str, float]:
    """Lo de _metros_lineales, pero solo la tela que sale de un rollo
    propio: un producto impreso afuera no gasta nada (ver imprime_afuera).
    core.repositorio_materiales sigue usando _metros_lineales, porque los
    materiales se gastan igual."""
    if imprime_afuera(producto_interno):
        return "", 0.0
    return _metros_lineales(producto_interno)


def metros_necesarios(productos_internos: list[dict]) -> dict[str, float]:
    """{textil: metros lineales totales que necesita esta lista de
    productos} — agrupa por textil, sumando todos los productos que lo
    usan. Cada producto ya trae sumado su MARGEN_TENSION_ML (ver
    _metros_lineales), así que el total por textil también lo incluye —
    2 productos del mismo textil suman 2 márgenes, uno por cada uno."""
    necesarios: dict[str, float] = {}
    for p in productos_internos:
        textil, metros = _metros_de_rollo(p)
        if textil and metros:
            necesarios[textil] = necesarios.get(textil, 0.0) + metros
    return necesarios


def stock_por_textil() -> dict[str, float]:
    """{textil: suma de metros_restantes de todos sus rollos SIN
    decomisionar (viven en Activos/) Y con Estado "activo" (ver
    cambiar_estado_rollo) — un rollo puesto en "inactivo" a mano cuenta
    como 0 acá, aunque le queden metros y siga viéndose en la tabla."""
    stock: dict[str, float] = {}
    for r in listar_rollos():
        if r.get("estado", "activo") != "activo":
            continue
        textil = r.get("nombre_textil", "")
        stock[textil] = stock.get(textil, 0.0) + r.get("metros_restantes", 0.0)
    return stock


def avisos_stock(rollos: list[dict] | None = None, minimo: float | None = None) -> list[dict]:
    """Un aviso por cada textil que no tiene `minimo` metros disponibles de
    forma "cómoda" — pedido de Bruno (2026-09-12), para el ícono de aviso
    del menú principal (menu.html). Tres niveles de gravedad, de menor a
    mayor:

      "amarilla" — ningún rollo ACTIVO llega a `minimo` por sí solo, pero
                   sí hay uno INACTIVO que sí llega: alcanza con
                   reactivarlo (ver ajustar_estado) para resolverlo.
      "naranja"  — ningún rollo individual (activo o inactivo) llega a
                   `minimo` por sí solo, pero la SUMA de todos los rollos
                   de ese textil sí alcanza: hay tela, pero repartida en
                   rollos chicos — conviene cargar un rollo nuevo grande.
      "roja"     — ni sumando TODOS los rollos de ese textil se llega a
                   `minimo`: no alcanza ni combinando lo que hay, hace
                   falta comprar más tela.

    Un textil con al menos un rollo activo que por sí solo ya llega a
    `minimo` no genera aviso. Solo se consideran textiles que tengan al
    menos un rollo cargado en Inventario (activo o inactivo) — uno del
    catálogo que nunca se compró como rollo queda afuera a propósito:
    esto avisa sobre stock que se está agotando, no sobre qué textiles
    todavía no se cargaron nunca.

    `rollos` se puede pasar ya leído (ver ui.api_menu.ApiMenu.
    obtener_resumen, que ya llama a listar_rollos() para la tabla y evita
    leerlo dos veces) — si no se pasa, lo lee acá. `minimo` en None usa
    core.config.STOCK_MINIMO_ML — por atributo de módulo, no importado
    suelto, para que un cambio en caliente de ese valor (futuro módulo de
    configuración) se refleje sin reiniciar nada.

    Si core.config.AVISOS_STOCK_HABILITADOS es False, devuelve siempre []
    sin leer ni calcular nada — el interruptor pensado para que el futuro
    módulo de configuración pueda apagar estos avisos por completo. Mismo
    resultado si el módulo Inventario está apagado (ver
    _inventario_habilitado) — el ícono de aviso ya queda oculto del lado
    del cliente (menu.html chequea modulos_habilitados.inventario), pero
    conviene que el backend tampoco calcule nada de más."""
    if not _config.AVISOS_STOCK_HABILITADOS or not _inventario_habilitado():
        return []
    if rollos is None:
        rollos = listar_rollos()
    if minimo is None:
        minimo = _config.STOCK_MINIMO_ML

    por_textil: dict[str, list[dict]] = {}
    for r in rollos:
        textil = r.get("nombre_textil", "")
        if not textil:
            continue
        por_textil.setdefault(textil, []).append(r)

    avisos = []
    for textil, lista in por_textil.items():
        activos = [r for r in lista if r.get("estado", "activo") == "activo"]
        if any(r.get("metros_restantes", 0.0) >= minimo for r in activos):
            continue
        inactivos = [r for r in lista if r.get("estado", "activo") != "activo"]
        total = sum(r.get("metros_restantes", 0.0) for r in lista)
        if any(r.get("metros_restantes", 0.0) >= minimo for r in inactivos):
            severidad = "amarilla"
        elif total >= minimo:
            severidad = "naranja"
        else:
            severidad = "roja"
        avisos.append({"textil": textil, "severidad": severidad, "metros": round(total, 2)})
    return avisos


def _asignar_rollos_por_producto(productos_internos: list[dict], rollos: list[dict],
                                 dividir: bool = False) -> list[dict]:
    """Para cada producto interno, UN SOLO rollo activo del textil que le
    corresponde — el de MENOS metros restantes ENTRE LOS QUE ALCANZAN a
    cubrirlo por sí solos (no simplemente el más chico de todos) — o
    `None` si ningún rollo, por sí solo, tiene suficiente, aunque la SUMA
    de varios sí alcanzaría.

    Nunca se reparte un producto entre dos rollos — pedido explícito de
    Bruno (2026-09-15): cada vez que se carga un rollo nuevo en la
    impresora se pierde otro MARGEN_TENSION_ML de margen de tensión (ver
    esa constante); partir un producto en dos rollos gastaría ese margen
    dos veces por el mismo producto, un desperdicio de tela evitable. Ojo,
    esto es DISTINTO de "un solo rollo por OP": varios productos de la
    misma OP (incluso del mismo textil) sí pueden terminar cada uno en un
    rollo distinto — la restricción es por producto, no por OP.

    Prioriza el rollo más chico que alcance (mismo criterio de siempre:
    forzar a terminar los rollos flacos que se acumulan en vez de abrir
    siempre uno grande) simulando sobre una COPIA local de `rollos` (no
    los mutados de verdad) — se re-arma la lista de candidatos en cada
    producto, así un producto no puede "ver" metros que un producto
    anterior de la lista ya se quedó. El orden de `productos_internos`
    importa: el primero de la lista tiene prioridad sobre el segundo si
    compiten por el mismo rollo.

    Con `dividir` (pedido de Bruno, 2026-12-22), un producto al que ningún
    rollo le alcanza solo reparte sus UNIDADES entre varios rollos (ver
    _dividir_en_rollos): cada pieza sale entera de un rollo, nunca de dos.
    Solo pasa si el usuario lo aceptó al aprobar (ver
    ApiVerCotizacion.division_rollos).

    Devuelve, en el MISMO ORDEN que `productos_internos`, un dict
    {"textil", "necesario", "rollo", "partes"} por producto ("rollo" es el
    dict de la copia local si salió de uno solo, o None; "partes" es
    [{"rollo", "unidades", "metros"}], una por rollo, vacía si no alcanzó) — compartida por calcular_faltantes (¿alcanza
    todo?) y consumir_para_op (la asignación real), para que las dos vean
    EXACTAMENTE la misma disponibilidad y nunca queden desincronizadas."""
    copia = {r["id"]: dict(r) for r in rollos}
    resultado = []
    for producto in productos_internos:
        textil, necesario = _metros_de_rollo(producto)
        if not textil or necesario <= 0:
            resultado.append({"textil": textil, "necesario": necesario, "rollo": None, "partes": []})
            continue

        candidatos = sorted(
            (r for r in _rollos_del_textil(copia, textil) if r.get("metros_restantes", 0.0) >= necesario),
            key=lambda r: r.get("metros_restantes", 0.0),
        )
        if candidatos:
            elegido = candidatos[0]
            elegido["metros_restantes"] = round(elegido["metros_restantes"] - necesario, 3)
            resultado.append({"textil": textil, "necesario": necesario, "rollo": elegido,
                              "partes": [{"rollo": elegido, "unidades": _unidades(producto), "metros": necesario}]})
            continue

        partes = _dividir_en_rollos(producto, _rollos_del_textil(copia, textil)) if dividir else None
        if not partes:
            resultado.append({"textil": textil, "necesario": necesario, "rollo": None, "partes": []})
            continue
        for parte in partes:
            parte["rollo"]["metros_restantes"] = round(parte["rollo"]["metros_restantes"] - parte["metros"], 3)
        resultado.append({"textil": textil, "necesario": sum(pt["metros"] for pt in partes),
                          "rollo": None, "partes": partes})
    return resultado


def _rollos_del_textil(rollos: dict, textil: str) -> list[dict]:
    return [r for r in rollos.values() if r.get("nombre_textil") == textil
            and r.get("estado", "activo") == "activo" and r.get("metros_restantes", 0.0) > 0]


def _unidades(producto_interno: dict) -> int:
    try:
        return int(producto_interno.get("cantidad") or 0)
    except (TypeError, ValueError):
        return 0


def _metros_para(producto_interno: dict, unidades: int) -> float:
    """Los metros de rollo (con su margen) de `unidades` piezas de este
    producto, con la misma cuenta que el producto entero."""
    return _metros_de_rollo({**producto_interno, "cantidad": unidades})[1]


def _dividir_en_rollos(producto_interno: dict, rollos: list[dict]) -> list[dict] | None:
    """Reparte las unidades de un producto que no cabe en ningún rollo solo
    (pedido de Bruno, 2026-12-22). Una pieza nunca se reparte: si a un rollo
    le quedan 5 m y cada pieza gasta 10, esos 5 m no se usan.

    Empieza por el rollo con más metros y le pone todas las piezas que caben;
    lo que queda va al más chico que alcance solo, o si ninguno alcanza, al
    siguiente más grande, y así. Cada rollo suma su propio margen de tensión
    (MARGEN_TENSION_ML), porque cada uno se carga en la impresora.

    Devuelve [{"rollo", "unidades", "metros"}] (sin tocar los rollos), o None
    si ni así alcanza (o el producto es de una sola pieza)."""
    quedan = _unidades(producto_interno)
    if quedan < 2:
        return None
    libres = sorted(rollos, key=lambda r: r.get("metros_restantes", 0.0), reverse=True)
    partes = []
    while quedan > 0 and libres:
        resto = _metros_para(producto_interno, quedan)
        alcanzan = [r for r in libres if r.get("metros_restantes", 0.0) >= resto]
        if alcanzan:
            elegido = min(alcanzan, key=lambda r: r.get("metros_restantes", 0.0))
            partes.append({"rollo": elegido, "unidades": quedan, "metros": resto})
            return partes
        grande = libres.pop(0)
        hay = grande.get("metros_restantes", 0.0)
        # Cuántas piezas caben en este rollo (los metros crecen con las piezas).
        bajo, alto = 0, quedan - 1
        while bajo < alto:
            medio = (bajo + alto + 1) // 2
            if _metros_para(producto_interno, medio) <= hay:
                bajo = medio
            else:
                alto = medio - 1
        if bajo == 0:
            return None   # ni una pieza cabe en el más grande que queda
        partes.append({"rollo": grande, "unidades": bajo, "metros": _metros_para(producto_interno, bajo)})
        quedan -= bajo
    return None


def rollo_para_producto(producto_interno: dict, rollos: list[dict]) -> dict | None:
    """El rollo del que saldría este producto si se aprobara hoy, solo (sin
    los demás productos de la cotización): misma regla que
    _asignar_rollos_por_producto. None si ninguno alcanza, o con Inventario
    apagado. Lo usa core.precios_textiles para cobrar un textil por rollo."""
    if not _inventario_habilitado():
        return None
    return _asignar_rollos_por_producto([producto_interno], rollos)[0]["rollo"]


def calcular_faltantes(productos_internos: list[dict], dividir: bool = False) -> list[dict]:
    """Textiles que NO alcanzan para cubrir `productos_internos`: lista de
    {textil, necesario, disponible, faltante} (metros lineales, 2
    decimales) — vacía si hay stock suficiente de todos. Usado tanto para
    el aviso de nueva-cotizacion.html como para bloquear la aprobación de
    una cotización (ver ui/dialogo_aprobar.py).

    "Suficiente" ya NO es solo "la suma de los rollos del textil alcanza"
    — corre la misma simulación de un-solo-rollo-por-producto que
    consumir_para_op (ver _asignar_rollos_por_producto), así que un
    textil con stock de sobra pero repartido en rollos chicos (ninguno
    alcanza solo para un producto grande) SÍ aparece acá como faltante,
    aunque la suma total diga que "hay tela". `necesario` sigue siendo el
    total que necesitan TODOS los productos de ese textil (mismo criterio
    que antes); `faltante` es la parte de ese total que corresponde a
    productos que se quedaron sin ningún rollo que los cubra solos.

    Con `dividir`, un producto puede repartir sus unidades entre varios
    rollos (ver _dividir_en_rollos): solo falta lo que ni así se cubre.

    Con Inventario apagado (ver _inventario_habilitado) da siempre []: sin
    esto, aprobar CUALQUIER cotización quedaría bloqueado por "falta de
    stock" apenas se desactivara el módulo."""
    if not _inventario_habilitado():
        return []
    from core.catalogo import refrescar
    refrescar()
    rollos = listar_rollos()
    asignaciones = _asignar_rollos_por_producto(productos_internos, rollos, dividir)
    necesarios = metros_necesarios(productos_internos)
    disponible = stock_por_textil()

    faltante_por_textil: dict[str, float] = {}
    for asign in asignaciones:
        if asign["textil"] and asign["necesario"] > 0 and not asign["partes"]:
            faltante_por_textil[asign["textil"]] = faltante_por_textil.get(asign["textil"], 0.0) + asign["necesario"]

    faltantes = []
    for textil, faltante in faltante_por_textil.items():
        faltantes.append({
            "textil":     textil,
            "necesario":  round(necesarios.get(textil, 0.0), 2),
            "disponible": round(disponible.get(textil, 0.0), 2),
            "faltante":   round(faltante, 2),
        })
    return faltantes


def _escalar_variantes(montos: dict | None, factor: float) -> dict | None:
    """Un monto en sus cuatro formas (ver core.lista_precios), por `factor`."""
    if montos is None:
        return None
    return {k: round(v * factor, 2) for k, v in montos.items()}


def division_propuesta(productos_internos: list[dict]) -> list[dict]:
    """Los productos que, para aprobar, tendrían que repartir sus unidades
    entre varios rollos (ver _dividir_en_rollos), con cómo quedaría cada uno:
    [{"indice", "textil", "unidades", "partes": [{"id", "unidades",
    "metros"}]}]. Vacía si no hace falta dividir nada, o si ni dividiendo
    alcanza (eso lo dice calcular_faltantes con dividir=True)."""
    if not _inventario_habilitado():
        return []
    from core.catalogo import refrescar
    refrescar()
    rollos = listar_rollos()
    asignaciones = _asignar_rollos_por_producto(productos_internos, rollos, dividir=True)
    if any(a["textil"] and a["necesario"] > 0 and not a["partes"] for a in asignaciones):
        return []
    return [
        {"indice": i, "textil": a["textil"], "unidades": sum(pt["unidades"] for pt in a["partes"]),
         "partes": [{"id": pt["rollo"]["id"], "unidades": pt["unidades"], "metros": round(pt["metros"], 2)}
                    for pt in a["partes"]]}
        for i, a in enumerate(asignaciones) if len(a["partes"]) > 1
    ]


def consumir_para_op(productos_internos: list[dict], numero_op, referencia: str = "",
                     cobros: list[dict] | None = None, dividir: bool = False) -> list[list[dict]]:
    """Descuenta de los rollos el material que gasta `productos_internos`
    — se llama SOLO al aprobar una cotización (ui/dialogo_aprobar.py),
    nunca antes: es el único momento en que el material se da por gastado
    de verdad (ver docstring del módulo). Cada producto descuenta su ML/M²
    real MÁS MARGEN_TENSION_ML (ver _metros_lineales) — la máquina gasta
    esa tela igual, así que también sale de stock.

    De qué rollo se descuenta cada producto NO lo elige el usuario — ver
    _asignar_rollos_por_producto: un solo rollo por producto (nunca
    repartido en dos, para no perder MARGEN_TENSION_ML dos veces),
    siempre el más chico que alcance solo, para forzar a terminar los
    rollos flacos que se acumulan antes de abrir uno grande.

    Un mismo rollo puede tocarle a MÁS DE UN producto de la misma OP (dos
    productos del mismo textil, por ejemplo) — en ese caso el HISTORIAL
    DEL ROLLO queda con UN SOLO registro de consumo por OP (no uno por
    producto), sumando los metros de todos los productos que le tocaron —
    pedido de Bruno (2026-09-16): "una OP debería contar como 1 solo
    consumo, se suma todo lo que se usó de una tela". `referencia` es el
    cliente/empresa de la OP; junto con `numero_op` y el/los tema(s)/obs
    de los productos que aportaron a ese consumo (unidos con "; ", sin
    repetir), quedan grabados en el registro (ver _agregar_registro) para
    que ver-rollo.html pueda mostrar de dónde salió cada metro.

    Esto es DISTINTO del valor de retorno: `RollosUsados`, lo que lee el
    panel de producción (recursos/panel_tv/display_op.html), SIGUE siendo
    por producto — cada tarjeta de producto necesita saber SU PROPIO
    rollo/metraje, no un total agregado de toda la OP.

    Devuelve, en el MISMO ORDEN que `productos_internos`, qué rollo le
    tocó a cada producto: [[{"id", "metros"}], ...] — un elemento por
    producto (lista vacía si ningún rollo alcanzó solo). Con `dividir`
    (el usuario lo aceptó al aprobar, ver division_propuesta), un producto
    repartido trae uno por rollo, con sus "unidades". Esto
    es lo que ui/api_ver_cotizacion.py graba en producto["RollosUsados"]
    de la OP — la asignación se decide UNA vez, acá, no se recalcula
    después.

    Asume que ya se validó con calcular_faltantes() que alcanza — si por
    alguna razón no alcanzara (stock cambió entre el chequeo y la
    aprobación), un producto se queda sin rollo asignado y sigue sin
    reventar: frenar la aprobación es responsabilidad de quien llama, no
    de esta función.

    Con Inventario apagado (ver _inventario_habilitado) no toca NADA: cada
    producto queda sin rollo asignado (mismas listas vacías que "no
    alcanzó"), así que ninguna OP aprobada con el módulo apagado escribe
    RollosUsados ni descuenta ningún rollo.

    `cobros`: lo que cobró la cotización por cada producto, en el mismo orden
    (ver core.lista_precios.cobros_por_producto); el registro de consumo de
    cada rollo guarda la suma de lo que cobraron los productos que salieron de
    él ("cobrado", en sus cuatro formas), para el reporte mensual."""
    if not _inventario_habilitado():
        return [[] for _ in productos_internos]
    from core.lista_precios import sumar_variantes
    rollos = listar_rollos()
    asignaciones = _asignar_rollos_por_producto(productos_internos, rollos, dividir)
    descripcion = f"OP {numero_op}" + (f" · {referencia}" if referencia else "")

    por_id = {r["id"]: r for r in rollos}
    asignacion_por_producto: list[list[dict]] = []

    # Agrupado por rollo tocado (no por producto) — un solo registro de
    # consumo por rollo al final, sumando lo que le tocó a cada producto
    # que cayó ahí. temas/obs son listas (no sets): preservan el orden de
    # aparición, que es más legible que un orden arbitrario al mostrarlos
    # unidos.
    consumo_por_rollo: dict[str, dict] = {}

    cobros = cobros or [None] * len(productos_internos)
    for producto, asign, cobro in zip(productos_internos, asignaciones, cobros):
        partes = asign["partes"]
        if not partes:
            asignacion_por_producto.append([])
            continue

        dividido = len(partes) > 1
        usados = []
        for parte in partes:
            id_rollo, metros = parte["rollo"]["id"], parte["metros"]
            usado = {"id": id_rollo, "metros": round(metros, 3)}
            if dividido:
                usado["unidades"] = parte["unidades"]
            usados.append(usado)

            acumulado = consumo_por_rollo.setdefault(id_rollo, {"metros": 0.0, "temas": [], "obss": [], "cobrado": None})
            acumulado["metros"] += metros
            if cobro is not None and cobro.get("textil") is not None:
                # Un producto repartido reparte también lo que cobró, por metros.
                parte_cobro = cobro.get("textil")
                if dividido:
                    parte_cobro = _escalar_variantes(parte_cobro, metros / asign["necesario"])
                acumulado["cobrado"] = sumar_variantes(acumulado["cobrado"], parte_cobro)
            tema = (producto.get("tema") or "").strip()
            obs = (producto.get("obs") or "").strip()
            if tema and tema not in acumulado["temas"]:
                acumulado["temas"].append(tema)
            if obs and obs not in acumulado["obss"]:
                acumulado["obss"].append(obs)
        asignacion_por_producto.append(usados)

    tocados: dict[str, dict] = {}
    for id_rollo, datos in consumo_por_rollo.items():
        r = por_id[id_rollo]
        anterior = r.get("metros_restantes", 0.0)
        nuevo = round(anterior - datos["metros"], 3)
        r["metros_restantes"] = nuevo
        _agregar_registro(
            r, tipo="consumo", anterior=anterior, nuevo=nuevo, descripcion=descripcion,
            numero_op=numero_op, cliente=referencia,
            tema="; ".join(datos["temas"]), obs="; ".join(datos["obss"]),
            valor_venta=r.get("valor"), cobrado=datos["cobrado"],
        )
        tocados[id_rollo] = r

    for r in tocados.values():
        _escribir_rollo(carpeta_activos(), r)
    return asignacion_por_producto


def _numero_op_igual(a, b) -> bool:
    try:
        return int(a) == int(b)
    except (TypeError, ValueError):
        return False


def revertir_consumo_op(numero_op) -> list[str]:
    """Devuelve a los rollos lo que les descontó aprobar la OP `numero_op`
    — al recotizarla (ui/dialogo_recotizar.py), pedido de Bruno
    (2026-10-24): recotizar deshace la aprobación, y eso incluye la tela.

    El consumo no se borra: queda en el historial marcado "revertido" (con
    la fecha y los metros devueltos) y en 0 (antes == después), así sigue
    viéndose que la OP se aprobó y se recotizó. Como cada entrada guarda la
    cantidad de antes y después, las entradas POSTERIORES a ese consumo se
    corren en los mismos metros: si no, el historial diría que después del
    consumo había menos de lo que hubo. Busca también entre los
    decomisionados (el rollo pudo haberse decomisionado después).

    Una OP recotizada y vuelta a aprobar tiene consumos nuevos: solo se
    revierten los que todavía no lo están. Devuelve las fechas (dd/mm/aaaa)
    de los consumos revertidos, para recalcular los reportes de esos meses
    (ver core.reportes_inventario.recalcular_desde). Con Inventario apagado
    no toca nada."""
    if not _inventario_habilitado():
        return []
    fechas = []
    archivos = list(carpeta_activos().glob("*.json")) + list(carpeta_decomisionados().rglob("*.json"))
    for archivo in archivos:
        r = _leer_rollo(archivo)
        if r is None:
            continue
        usos = r.get("usos", [])
        cambiado = False
        for i, e in enumerate(usos):
            if e.get("tipo") != "consumo" or e.get("revertido") or not _numero_op_igual(e.get("numero_op"), numero_op):
                continue
            metros = round((e.get("metros_restantes_anterior") or 0.0) - (e.get("metros_restantes_nuevo") or 0.0), 3)
            e["metros_restantes_nuevo"] = e.get("metros_restantes_anterior", 0.0)
            e["metros_revertidos"] = metros
            e["revertido"] = _hoy_dma()
            for posterior in usos[i + 1:]:
                for clave in ("metros_restantes_anterior", "metros_restantes_nuevo"):
                    posterior[clave] = round((posterior.get(clave) or 0.0) + metros, 3)
            r["metros_restantes"] = round((r.get("metros_restantes") or 0.0) + metros, 3)
            fechas.append(e.get("fecha", ""))
            cambiado = True
        if cambiado:
            _escribir_rollo(archivo.parent, r)
    return fechas
