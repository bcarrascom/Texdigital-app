"""
core/presentar_op.py
Genera el documento HTML imprimible de una OP (orden de producción) para
los trabajadores de planta — recursos/plantilla_op.html con los datos
reales. A diferencia de la cotización para el cliente
(core/presentar_cotizacion.py), este documento NO muestra ningún precio ni
valor de los productos: solo medidas, cantidades, y un recuento de qué
materiales hacen falta (textiles, estructuras, terminaciones y materiales
de caja), calculado desde la geometría de cada producto — nunca desde
core.precios.
"""

from pathlib import Path

from core.documento_html import escribir as escribir_documento

from core.rutas import RECURSOS
from core.repositorio_ops import carpeta_html, op_inser_marcada
from core.titulo_impresion import titulo_impresion
from core.repositorio_cotizaciones import producto_desde_json
from core.precios import calcular_ml, parsear_valor_manual
from core.repositorio import TEXTILES_ANCHOS, ESTRUCTURAS_VALORES
from core import corte_backlight

RUTA_PLANTILLA = RECURSOS / "plantilla_op.html"

# Márgenes de costura para el corte de tela de backlight. La fórmula es la misma
# del Excel original (=SI($J$7="CAJA TERMINADA",[@ANCHO]+0.013,[@ANCHO]+0.023))
# pero los VALORES ya no: desde 2026-10-01 eran 1,5 y 2,5 cm (antes 1,3 y 2,3), y
# desde 2026-10-25 se editan en Configuración › Backlight (ver
# core.corte_backlight). Si alguna vez se vuelve a generar el Excel de OP, su
# fórmula interna sigue con los valores viejos — ver excel/generador_documentos.py,
# que solo escribe J7 y no toca la fórmula.
# "TerminacionesCaja" se guarda POR PRODUCTO (switch en el panel de backlight de
# nueva-cotizacion.html), no por OP: una misma OP puede mezclar cajas ya armadas
# con cajas que hay que montar. En la versión Tkinter era un valor único por
# cotización (vivía en el formulario del cliente) — las OPs guardadas con ese
# esquema se siguen leyendo, ver _terminaciones_caja_de.
_ETIQUETA_TERMINACIONES_CAJA = {
    "CAJA TERMINADA": "Caja terminada",
    "AREA VISUAL":    "Área visual",
}


def _margen_corte(terminaciones_caja: str) -> float:
    """Margen de costura que se le suma a cada medida: el de caja terminada si
    la caja viene terminada, el de área visual si lo que se midió es el área
    visual (hay que envolver más perfil) — ver core.corte_backlight.margen."""
    return corte_backlight.margen(terminaciones_caja)


def _corte(medida: float, terminaciones_caja: str) -> float:
    """Medida de corte de tela (ancho o alto) para un producto backlight: la
    medida final del producto + el margen de costura (ver _margen_corte)."""
    return medida + _margen_corte(terminaciones_caja)


def _terminaciones_caja_de(p: dict, op_terminaciones_caja: str) -> str:
    """El valor que corresponde a ESTE producto.

    Si el producto lleva caja NUESTRA (p["Caja"] es un dict con el perfil), el
    margen es siempre el de caja terminada, sin mirar lo guardado: el ancho×alto
    cotizado ES la caja, porque de ahí sale el cálculo del perfil (decisión de
    Bruno, 2026-10-01 — en la pantalla el switch ni se muestra en ese caso, ver
    aplicarTipo en nueva-cotizacion.html). Se decide también acá, y no solo al
    guardar, porque esto es lo que el taller corta: una OP guardada con un valor
    que ya no corresponde no debe poder cortarse 1 cm de más.

    Si no, manda lo que eligió el usuario: primero el valor del producto (lo que
    guardan las cotizaciones desde 2026-10-01), después el de la OP completa
    (esquema viejo, un solo valor para todos los productos) y por último el
    default — así una OP vieja se reimprime con el mismo margen con el que se
    imprimió la primera vez."""
    if isinstance(p.get("Caja"), dict):
        return "CAJA TERMINADA"
    return p.get("TerminacionesCaja") or op_terminaciones_caja or "CAJA TERMINADA"


def _fmt_margen_cm(terminaciones_caja: str) -> str:
    """"(+2,5 cms)" — el margen que se le sumó a las medidas, para poder leerlo
    al lado del número de corte sin tener que saberse la fórmula de memoria
    (pedido de Bruno, 2026-10-01)."""
    cm = _margen_corte(terminaciones_caja) * 100
    return f"(+{_fmt_cantidad(cm)} cms)"


def _fmt_medida(valor: float) -> str:
    """1.5 -> '1,500' (formato chileno, 3 decimales, igual que la cotización)."""
    return f"{float(valor):.3f}".replace(".", ",")


def _fmt_cantidad(valor: float) -> str:
    """1234.5 -> '1.234,5' — separador de miles y coma decimal, sin
    decimales de sobra cuando el número es entero (formato chileno, pero
    para cantidades de material, no plata — no hay $)."""
    valor = round(valor, 2)
    if valor == int(valor):
        return f"{int(valor):,}".replace(",", ".")
    entero, _, decimales = f"{valor:,.2f}".partition(".")
    return entero.replace(",", ".") + "," + decimales.rstrip("0")


def _excedente_cm(m2: float) -> float:
    """Excedente de tela de un producto backlight, en cm, según sus propios
    m² (Ancho×Alto, sin Cantidad — es por unidad, no por el lote) — más
    superficie, más excedente para poder tensar la tela sobre la caja al
    instalar. Valor aparte del margen de costura del corte (ver _corte):
    no se suma a Corte ancho/alto, se muestra en su propia columna.
    Rangos fijos, dados por Bruno (2026-09-23):
      x ≤ 1 m²        -> 1 cm
      1 m² < x ≤ 2 m²  -> 1,5 cm
      2 m² < x ≤ 5 m²  -> 2 cm
      x > 5 m²         -> 2,5 cm"""
    if m2 <= 1:
        return 1.0
    if m2 <= 2:
        return 1.5
    if m2 <= 5:
        return 2.0
    return 2.5


def _metrica_producto(interno: dict) -> tuple[float, str]:
    """(cantidad_de_metros, unidad) de un producto — M² para backlight
    (Alto×Ancho×Cantidad), ML para el resto (misma fórmula que
    core.precios, pero acá es una medida física, no un costo).
    Los M² van redondeados a 2 decimales, que es lo que se imprime: los
    totales suman lo mismo que muestran las filas (antes 2,106 + 5,126
    se mostraban 2,11 y 5,13 y sumaban 7,23)."""
    if "tela" in interno:
        area = interno.get("alto", 0.0) * interno.get("ancho", 0.0) * interno.get("cantidad", 0)
        return round(area, 2), "M²"
    ancho_tela = TEXTILES_ANCHOS.get(interno.get("textil", ""))
    _, ml = calcular_ml(interno, ancho_tela)
    return (ml or 0.0), "ML"


def _fila_producto(p: dict, interno: dict, terminaciones_caja: str = "CAJA TERMINADA",
                   tabla_backlight: bool = False) -> tuple[str, float, str]:
    """Fila de la tabla de productos (sin precios). Devuelve el HTML de la
    fila, más (metros, unidad) para acumular en los totales. `terminaciones_caja`
    es el valor de la OP completa (esquema viejo) y solo se usa como respaldo del
    que traiga el producto (ver _terminaciones_caja_de); importa únicamente para
    productos backlight (agrega 2 columnas de corte de tela, ver _corte) — se
    ignora para el resto. `tabla_backlight` dice si la tabla tiene esas 2
    columnas: un producto normal en una OP que también trae backlight lleva
    2 celdas vacías, para no correr las columnas."""
    cantidad = p.get("Cantidad", 0)
    tema = p.get("Tema", "").strip() or "—"
    obs = p.get("Obs", "").strip()
    tema_celda = f'{tema}<div class="prod-obs">Observación: {obs}</div>' if obs else tema
    medidas = f"{_fmt_medida(p.get('Ancho', 0))} × {_fmt_medida(p.get('Alto', 0))} m"
    metros, unidad = _metrica_producto(interno)
    # Los ajustes manuales (montos escritos directo, ver
    # core.precios.parsear_valor_manual) no son un material real — no
    # se muestran acá, la OP es solo para producción.
    terminaciones = [t for t in interno.get("terminaciones", [])
                     if parsear_valor_manual(t) is None]

    if "Caja" in p:
        caja = p.get("Caja")
        con_caja = isinstance(caja, dict)
        # El margen de corte es por producto (ver _terminaciones_caja_de), así
        # que una OP puede traer una caja terminada y un área visual juntas.
        tc = _terminaciones_caja_de(p, terminaciones_caja)
        etiqueta_tc = _ETIQUETA_TERMINACIONES_CAJA.get(tc, _ETIQUETA_TERMINACIONES_CAJA["AREA VISUAL"])
        if con_caja:
            nombre = f"Backlight + Caja · {p.get('Tela', '')}"
            detalle = caja.get("perfil", "")
        else:
            nombre = f"Backlight · {p.get('Tela', '')}"
            # Con terminaciones ya no es "solo" tela (pedido de Bruno, 2026-11-26).
            detalle = "" if terminaciones else "Solo tela impresa"
        # Qué se midió (caja terminada vs área visual) va en la línea de detalle
        # del producto, no escondido en una sub-línea: es lo que decide el corte
        # de TODA la pieza, y el taller tiene que poder verlo sin buscarlo
        # (pedido de Bruno, 2026-10-01). Solo se rotula cuando la caja NO es
        # nuestra: ahí hubo una elección que comunicar. Con perfil propio el
        # margen es siempre el de caja terminada (ver _terminaciones_caja en
        # ui/api_cotizacion.py), así que el rótulo no informaría nada — el
        # margen igual se imprime más abajo, que es lo que el que corta necesita.
        if not con_caja:
            detalle = f"{detalle} · {etiqueta_tc}" if detalle else etiqueta_tc
        extras_html = (
            f'<div class="prod-extras"><b>Terminaciones:</b> {" · ".join(terminaciones)}</div>'
            if terminaciones else ""
        )
        corte_ancho = _fmt_medida(_corte(p.get("Ancho", 0), tc))
        corte_alto  = _fmt_medida(_corte(p.get("Alto", 0), tc))
        celdas_corte = f"""
        <td class="num">{corte_ancho} m</td>
        <td class="num">{corte_alto} m</td>"""
        # El excedente y el margen de corte van debajo de Medidas, no en su
        # propia columna (una columna más para un dato que solo aplica a
        # backlight angostaba demasiado el resto de la tabla) — mismo estilo
        # prod-obs que la Observación bajo Tema. El margen se muestra siempre,
        # con los dos valores posibles: así el que corta sabe de dónde salen las
        # medidas de corte sin tener que acordarse de la fórmula. Va solo el
        # monto, sin la palabra "Corte" (pedido de Bruno, 2026-10-01): las
        # columnas de al lado ya se llaman "Corte ancho"/"Corte alto".
        excedente = _fmt_cantidad(_excedente_cm(p.get("Ancho", 0) * p.get("Alto", 0)))
        medidas += f'<div class="prod-obs">{_fmt_margen_cm(tc)}</div>'
        medidas += f'<div class="prod-obs">Excedente: {excedente} cm</div>'
    else:
        celdas_corte = """
        <td class="num"></td>
        <td class="num"></td>""" if tabla_backlight else ""
        nombre = p.get("producto", "")
        detalle = p.get("Tela", "")
        partes_extra = []
        estructuras = [e for e in interno.get("estructuras", [])
                       if parsear_valor_manual(e) is None]
        if estructuras:
            partes_extra.append(f"<b>Estructuras:</b> {' · '.join(estructuras)}")
        if terminaciones:
            partes_extra.append(f"<b>Terminaciones:</b> {' · '.join(terminaciones)}")
        extras_html = (
            f'<div class="prod-extras">{"<br>".join(partes_extra)}</div>'
            if partes_extra else ""
        )

    # Impresa afuera (ver core.repositorio_inventario.imprime_afuera): el
    # taller tiene que verlo de un vistazo, para no imprimirla acá.
    externa_html = '<div class="prod-externa">Impresión externa</div>' if p.get("ImpresionExterna") else ""

    fila = f"""      <tr>
        <td>
          <div class="prod-nombre">{nombre}</div>
          <div class="prod-detalle">{detalle}</div>
          {externa_html}
          {extras_html}
        </td>
        <td>{medidas}</td>
        <td class="num">{cantidad}</td>
        <td>{tema_celda}</td>{celdas_corte}
        <td class="num">{_fmt_cantidad(metros)} {unidad}</td>
      </tr>"""
    return fila, metros, unidad


def _bloque_valores(titulo: str, filas: list[tuple[str, str]]) -> str:
    """Bloque <div class="mat-bloque"> con nombre + cantidad (Textiles,
    Materiales de caja) — "" (nada) si la OP no usa nada de ese tipo, en
    vez de mostrar una tabla vacía."""
    if not filas:
        return ""
    cuerpo = "\n".join(f"        <tr><td>{nombre}</td><td>{valor}</td></tr>" for nombre, valor in filas)
    return f"""      <div class="mat-bloque">
        <h3>{titulo}</h3>
        <table>
{cuerpo}
        </table>
      </div>"""


def _bloque_lista(titulo: str, nombres: list[str]) -> str:
    """Bloque <div class="mat-bloque"> solo con nombres, sin cantidades
    (Estructuras, Terminaciones) — "" si no hay ninguna."""
    if not nombres:
        return ""
    cuerpo = "\n".join(f'        <div class="mat-item">{nombre}</div>' for nombre in sorted(nombres))
    return f"""      <div class="mat-bloque">
        <h3>{titulo}</h3>
{cuerpo}
      </div>"""


def _recuento_materiales(productos_raw: list[dict], productos_internos: list[dict]):
    """
    Recorre todos los productos de la OP y arma 4 recuentos:
    - textiles: {nombre_tela: {"ML": total, "M²": total}}
    - estructuras: {nombre: {"ML": total, "unidades": total}} — ML para las
      que cobran por valorML, unidades (Cantidad del producto) para las
      que cobran por valorUNIT.
    - terminaciones: {nombre: total_ML}
    - caja: {(material, tipo): cantidad} — Perfil/Traseras/Luces 1/Luces 2/FP
      de los productos backlight, sumado entre todos.
    Todo en cantidades físicas, nunca en plata (core.precios no se usa acá).
    """
    textiles: dict[str, dict[str, float]] = {}
    estructuras: dict[str, dict[str, float]] = {}
    terminaciones: dict[str, float] = {}
    caja: dict[tuple[str, str], float] = {}

    for p, interno in zip(productos_raw, productos_internos):
        metros, unidad = _metrica_producto(interno)

        if "tela" in interno:
            tela = interno.get("tela", "")
            slot = textiles.setdefault(tela, {"ML": 0.0, "M²": 0.0})
            slot[unidad] += metros

            cant = interno.get("cantidad", 0)
            ancho = interno.get("ancho", 0.0)
            alto = interno.get("alto", 0.0)
            ml_perfil = ((ancho * 2) + (alto * 2)) / 6 * cant

            caja_dict = p.get("Caja")
            if isinstance(caja_dict, dict):
                if caja_dict.get("perfil"):
                    clave = ("Perfil", caja_dict["perfil"])
                    caja[clave] = caja.get(clave, 0.0) + ml_perfil
                for campo, etiqueta in (("traseras", "Traseras"), ("luces_1", "Luces 1"), ("luces_2", "Luces 2")):
                    info = caja_dict.get(campo)
                    if info and info.get("tipo") and info.get("cantidad_total"):
                        clave = (etiqueta, info["tipo"])
                        caja[clave] = caja.get(clave, 0.0) + info["cantidad_total"]
                fp = caja_dict.get("fp")
                if fp and fp.get("tipo") and fp.get("cantidad_total"):
                    clave = ("FP", fp["tipo"])
                    caja[clave] = caja.get(clave, 0.0) + fp["cantidad_total"]
            elif isinstance(caja_dict, str) and caja_dict.strip() and caja_dict.strip().lower() != "sin caja":
                clave = ("Perfil", caja_dict.strip())
                caja[clave] = caja.get(clave, 0.0) + ml_perfil
            for nombre in interno.get("terminaciones", []):
                if parsear_valor_manual(nombre) is None:
                    terminaciones[nombre] = terminaciones.get(nombre, 0.0) + metros
        else:
            tela = interno.get("textil", "")
            slot = textiles.setdefault(tela, {"ML": 0.0, "M²": 0.0})
            slot[unidad] += metros

            cant = interno.get("cantidad", 0)
            # Los ajustes manuales (ver core.precios.parsear_valor_manual)
            # no son un material real, se excluyen del recuento.
            for nombre in interno.get("estructuras", []):
                if parsear_valor_manual(nombre) is not None:
                    continue
                valores = ESTRUCTURAS_VALORES.get(nombre)
                slot_e = estructuras.setdefault(nombre, {"ML": 0.0, "unidades": 0.0})
                if valores and "valorUNIT" in valores:
                    slot_e["unidades"] += cant
                else:
                    slot_e["ML"] += metros
            for nombre in interno.get("terminaciones", []):
                if parsear_valor_manual(nombre) is not None:
                    continue
                terminaciones[nombre] = terminaciones.get(nombre, 0.0) + metros

    return textiles, estructuras, terminaciones, caja


def _html_textiles(textiles: dict) -> str:
    filas = []
    for nombre, cant in sorted(textiles.items()):
        partes = []
        if cant["ML"]:
            partes.append(f"{_fmt_cantidad(cant['ML'])} ML")
        if cant["M²"]:
            partes.append(f"{_fmt_cantidad(cant['M²'])} M²")
        filas.append((nombre, " · ".join(partes) or "—"))
    return _bloque_valores("Textiles", filas)


def _html_estructuras(estructuras: dict) -> str:
    return _bloque_lista("Estructuras", list(estructuras.keys()))


def _html_terminaciones(terminaciones: dict) -> str:
    return _bloque_lista("Terminaciones", list(terminaciones.keys()))


def _html_caja(caja: dict) -> str:
    filas = []
    for (material, tipo), cant in sorted(caja.items()):
        unidad = "ML" if material in ("Perfil",) else ("planchas" if material == "Traseras" else "un.")
        filas.append((f"{material} · {tipo}", f"{_fmt_cantidad(cant)} {unidad}"))
    return _bloque_valores("Materiales de caja", filas)


def _html_materiales_inventario(productos_internos: list[dict]) -> str:
    """Bloque "Materiales": los materiales no textiles de Inventario que este
    trabajo va a gastar, con la cantidad (pedido de Bruno, 2026-10-01).

    Antes no aparecían en la OP para NINGÚN tipo de producto —ni backlight ni
    estándar— aunque sí se descontaban del stock al aprobar: el taller no tenía
    forma de saber desde la hoja que ese trabajo lleva silicona u ojalillos. La
    cuenta es la misma que descuenta el stock (core.repositorio_materiales.
    consumo_estimado), no una aproximación aparte.

    Import adentro de la función: este módulo no depende de Inventario para
    armar el resto del documento, y así una instalación sin esa carpeta sigue
    imprimiendo OPs."""
    from core.repositorio_materiales import consumo_estimado

    filas = []
    for nombre, det in sorted(consumo_estimado(productos_internos).items()):
        unidad = "ML" if det["tipo"] == "metro" else "un."
        filas.append((nombre, f"{_fmt_cantidad(det['consumo'])} {unidad}"))
    return _bloque_valores("Materiales", filas)


def _encabezado_productos(es_backlight: bool) -> str:
    """<thead> de la tabla de productos. Backlight suma 2 columnas de
    corte de tela (ver _corte) — el resto de las columnas se angostan
    para que sigan entrando cómodas en la hoja (ver docstring del módulo:
    esto solo pasa en OPs backlight, las demás quedan exactamente igual
    que antes). El excedente (ver _excedente_cm) NO tiene columna propia
    — va como sub-línea bajo Medidas (ver _fila_producto), para no angostar
    todavía más el resto de la tabla."""
    if es_backlight:
        return """      <tr>
        <th style="width:30%">Producto</th>
        <th style="width:14%">Medidas</th>
        <th class="num" style="width:8%">Cant.</th>
        <th style="width:14%">Tema</th>
        <th class="num" style="width:11%">Corte ancho</th>
        <th class="num" style="width:11%">Corte alto</th>
        <th class="num" style="width:12%">Metros impresos</th>
      </tr>"""
    return """      <tr>
        <th style="width:38%">Producto</th>
        <th style="width:16%">Medidas</th>
        <th class="num" style="width:10%">Cant.</th>
        <th style="width:20%">Tema</th>
        <th class="num" style="width:16%">Metros impresos</th>
      </tr>"""


def _fila_totales(es_backlight: bool, total_cantidad: int, total_metros_txt: str) -> str:
    """Fila de totales — mismo número de columnas que _encabezado_productos
    (2 <td> vacíos de más para Corte ancho/alto en backlight)."""
    celdas_corte = "\n        <td></td>\n        <td></td>" if es_backlight else ""
    return f"""      <tr class="fila-totales">
        <td></td>
        <td></td>
        <td class="num">{total_cantidad}</td>
        <td></td>{celdas_corte}
        <td class="num">{total_metros_txt}</td>
      </tr>"""


def generar_html(op: dict) -> Path:
    """Genera el HTML de la OP y lo deja guardado en carpeta_html() (de
    core.repositorio_ops). Devuelve la ruta del archivo."""
    plantilla = RUTA_PLANTILLA.read_text(encoding="utf-8")

    numero = op.get("Cotizacion", "")
    productos_raw = op.get("productos", [])
    productos_internos = [producto_desde_json(p) for p in productos_raw]
    # Con un solo backlight la tabla lleva las columnas de corte, aunque el
    # primer producto sea normal (antes se miraba solo el primero, y en una
    # OP mixta las filas backlight tenían 2 celdas más que el encabezado).
    es_backlight = any("Caja" in p for p in productos_raw)
    terminaciones_caja = op.get("TerminacionesCaja", "CAJA TERMINADA")

    nombre_trabajo = op.get("Nombre", "").strip()
    nombre_trabajo_bloque = (
        f'<div class="trabajo">{nombre_trabajo}</div>' if nombre_trabajo else ""
    )

    contacto = op.get("Contacto", "")
    email = op.get("Email", "")
    contacto_email = " · ".join(x for x in (contacto, email) if x)

    descripcion = op.get("Descripcion", "").strip()
    descripcion_bloque = (
        f'<div class="descripcion"><b>Descripción</b>\n    {descripcion}\n  </div>'
        if descripcion else ""
    )

    # Casillero "OP INSER": se imprime VACÍO, a propósito. El N° de ingreso en
    # el proveedor de impresión Inser no se conoce cuando se arma la OP — se
    # escribe con lápiz sobre la hoja ya impresa (pedido de Bruno, 2026-10-01),
    # así que acá solo se reserva el recuadro donde va. Se incluye nada más que
    # si la OP está marcada en ver-op.html (ver repositorio_ops.op_inser_marcada):
    # una OP que no pasa por Inser no lleva un recuadro para nada.
    op_inser_bloque = (
        '<div class="dato inser"><div class="k">OP Inser</div>'
        '<div class="inser-caja"></div></div>'
        if op_inser_marcada(op) else ""
    )

    filas_html = []
    total_cantidad = 0
    total_ml = 0.0
    total_m2 = 0.0
    for p, interno in zip(productos_raw, productos_internos):
        fila, metros, unidad = _fila_producto(p, interno, terminaciones_caja, es_backlight)
        filas_html.append(fila)
        total_cantidad += p.get("Cantidad", 0)
        if unidad == "ML":
            total_ml += metros
        else:
            total_m2 += metros

    partes_total_metros = []
    if total_ml:
        partes_total_metros.append(f"{_fmt_cantidad(total_ml)} ML")
    if total_m2:
        partes_total_metros.append(f"{_fmt_cantidad(total_m2)} M²")
    total_metros_txt = " · ".join(partes_total_metros) or "—"

    textiles, estructuras, terminaciones, caja = _recuento_materiales(productos_raw, productos_internos)

    bloques = [
        _html_textiles(textiles),
        _html_estructuras(estructuras),
        _html_terminaciones(terminaciones),
        _html_caja(caja),
        _html_materiales_inventario(productos_internos),
    ]
    bloques = [b for b in bloques if b]  # solo los tipos de material que la OP realmente usa
    seccion_materiales = (
        f'  <div class="materiales">\n    <div class="mat-grid">\n'
        f'{chr(10).join(bloques)}\n    </div>\n  </div>'
        if bloques else ""
    )

    reemplazos = {
        # El <title> es el nombre que el navegador propone al "Guardar como
        # PDF" — ver core/titulo_impresion.py.
        "{{titulo}}":           titulo_impresion(numero, nombre_trabajo,
                                                 op.get("Empresa", "")),
        "{{numero}}":           str(numero),
        "{{fecha_ingreso}}":    op.get("Fecha_ingreso", ""),
        "{{fecha_entrega}}":    op.get("Fecha_entrega", ""),
        "{{nombre_trabajo_bloque}}": nombre_trabajo_bloque,
        "{{empresa}}":          op.get("Empresa", ""),
        "{{contacto_email}}":   contacto_email,
        "{{descripcion_bloque}}": descripcion_bloque,
        "{{op_inser_bloque}}": op_inser_bloque,
        "{{encabezado_productos}}": _encabezado_productos(es_backlight),
        "{{filas_productos}}":  "\n".join(filas_html),
        "{{fila_totales}}":     _fila_totales(es_backlight, total_cantidad, total_metros_txt),
        "{{seccion_materiales}}": seccion_materiales,
    }
    html = plantilla
    for placeholder, valor in reemplazos.items():
        html = html.replace(placeholder, str(valor))

    destino = carpeta_html() / f"{numero}.html"
    escribir_documento(destino, html)
    return destino
