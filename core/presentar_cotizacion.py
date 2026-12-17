"""
core/presentar_cotizacion.py
Genera el documento HTML imprimible de una cotización (recursos/plantilla_cotizacion.html
con los datos reales), para mostrarle al cliente o guardar como PDF (botón
"Guardar como PDF" de la propia plantilla, window.print()).

Sustitución simple por texto (.replace), sin dependencia de templating —
la plantilla es HTML+CSS fijo, lo único que cambia entre cotizaciones es
el contenido de los placeholders {{...}}.
"""

from pathlib import Path

from core.documento_html import escribir as escribir_documento

from core.rutas import RECURSOS
from core import lista_precios
from core.repositorio_cotizaciones import carpeta_html
from core.titulo_impresion import titulo_impresion
from core.precios import (
    costo_cotizacion, costo_producto, formatear_clp, parsear_valor_manual,
    ml_o_area_facturable_por_producto,
)

RUTA_PLANTILLA = RECURSOS / "plantilla_cotizacion.html"


def _fmt_medida(valor: float) -> str:
    """1.5 -> '1,500' (formato chileno, 3 decimales, como el mockup)."""
    return f"{float(valor):.3f}".replace(".", ",")


def _fila_producto(p: dict, interno: dict, kwargs: dict, ml_o_area_facturable: float | None = None) -> str:
    # `interno` es `p` en el esquema interno (producto_desde_json, que ya
    # migra el esquema viejo de una sola Estructura/Terminación a listas) —
    # el mismo para el costo y para lo que se muestra, así los dos siempre
    # coinciden incluso en cotizaciones guardadas antes del modelo aditivo.
    # ml_o_area_facturable viene de ml_o_area_facturable_por_producto()
    # (calculado por generar_html() con la lista completa) — el piso mínimo
    # de facturación se aplica por grupo de textil/tela, no línea por línea
    # (ver core.precios, docstring "Piso mínimo de facturación"), así que
    # esta fila sola no puede decidirlo por su cuenta.
    # kwargs: la lista de precios de la cotización (ver core.lista_precios) —
    # el documento impreso cobra lo mismo que la pantalla.
    costo = costo_producto(interno, ml_o_area_facturable=ml_o_area_facturable, **kwargs)
    cantidad = p.get("Cantidad", 0)
    valor_unit = formatear_clp(costo["valor_unitario"])
    total_fila = formatear_clp(costo["total"])
    medidas = f"{_fmt_medida(p.get('Ancho', 0))} × {_fmt_medida(p.get('Alto', 0))} m"
    # Mismo criterio que core/presentar_op.py: la observación del producto
    # se muestra siempre que tenga contenido, sea backlight o estándar —
    # antes no se mostraba en ningún lado de este documento (pedido de
    # Bruno, 2026-09-16, tras notar que faltaba al imprimir una cotización).
    obs = p.get("Obs", "").strip()
    obs_html = f'<div class="prod-obs">Observación: {obs}</div>' if obs else ""

    # Los ajustes manuales (montos escritos directo, ver
    # core.precios.parsear_valor_manual) se suman al total pero NUNCA
    # se muestran acá — el cliente solo ve el total del producto, no
    # el detalle de un parche puntual de precio.
    estructuras = [e for e in interno.get("estructuras", [])
                   if parsear_valor_manual(e) is None]
    terminaciones = [t for t in interno.get("terminaciones", [])
                     if parsear_valor_manual(t) is None]

    if "Caja" in p:
        caja = p.get("Caja")
        con_caja = isinstance(caja, dict)
        tema = p.get("Tema", "")
        if con_caja:
            nombre = f"Backlight + Caja · {p.get('Tela', '')}"
            detalle = caja.get("perfil", "")
        else:
            nombre = f"Backlight · {p.get('Tela', '')}"
            # Con terminaciones ya no es "solo" tela (pedido de Bruno,
            # 2026-11-26), y lo dice (2026-12-17): sin texto, los clientes
            # creían que el precio no incluía las terminaciones.
            detalle = "Textil con terminaciones" if terminaciones else "Solo tela impresa"
        if tema:
            detalle = f"{detalle} · Tema: {tema}" if detalle else f"Tema: {tema}"
        estructuras = []   # un backlight no tiene
    else:
        nombre = p.get("producto", "")
        tema = p.get("Tema", "")
        detalle = p.get("Tela", "")
        if tema:
            detalle = f"{detalle} · Tema: {tema}" if detalle else f"Tema: {tema}"

    partes_extra = []
    if estructuras:
        partes_extra.append(f"<b>Estructuras:</b> {' · '.join(estructuras)}")
    if terminaciones:
        partes_extra.append(f"<b>Terminaciones:</b> {' · '.join(terminaciones)}")
    extras_html = (
        f'<div class="prod-extras">{"<br>".join(partes_extra)}</div>'
        if partes_extra else ""
    )

    return f"""      <tr>
        <td>
          <div class="prod-nombre">{nombre}</div>
          <div class="prod-detalle">{detalle}</div>
          {extras_html}
          {obs_html}
        </td>
        <td>{medidas}</td>
        <td class="num">{cantidad}</td>
        <td class="num">{valor_unit}</td>
        <td class="num">{total_fila}</td>
      </tr>"""


def _fila_extra(nombre: str, valor: float) -> str:
    """Fila de un cargo aparte (Despacho, Instalación) en la tabla de
    productos — sin medidas ni cantidad (no es un producto), solo el
    nombre y el monto, sumado al total igual que cualquier otra fila. Se
    cobran a mano mientras el sistema no genera guías de despacho ni
    detalla la instalación."""
    monto = formatear_clp(valor)
    return f"""      <tr>
        <td>
          <div class="prod-nombre">{nombre}</div>
        </td>
        <td></td>
        <td class="num"></td>
        <td class="num"></td>
        <td class="num">{monto}</td>
      </tr>"""


def generar_html(json_dict: dict) -> Path:
    """Genera el HTML de la cotización y lo deja guardado en carpeta_html().
    Devuelve la ruta del archivo."""
    plantilla = RUTA_PLANTILLA.read_text(encoding="utf-8")

    numero = json_dict.get("Cotizacion", "")
    productos = json_dict.get("productos", [])

    descuento_pct = json_dict.get("Descuento", 0.0) or 0.0
    despacho = json_dict.get("Despacho")
    instalacion = json_dict.get("Instalacion")
    productos_internos, kwargs = lista_precios.internos_congelados(json_dict)
    totales = lista_precios.totales(json_dict, productos_internos, kwargs)
    # Mismo piso-por-grupo que usó costo_cotizacion() arriba — si cada fila
    # decidiera su propio piso por su cuenta, la suma de las filas podría no
    # coincidir con el total del documento (ver core.precios, docstring
    # "Piso mínimo de facturación").
    facturables = ml_o_area_facturable_por_producto(productos_internos, **kwargs)

    contacto = json_dict.get("Contacto", "")
    email    = json_dict.get("Email", "")
    contacto_email = " · ".join(x for x in (contacto, email) if x)

    descripcion = json_dict.get("Descripcion", "").strip()
    descripcion_bloque = (
        f'<div class="descripcion"><b>Descripción</b>\n    {descripcion}\n  </div>'
        if descripcion else ""
    )

    # Sin descuento, Neto == Neto total — mostrar ambas filas es redundante,
    # así que se omiten las dos y queda solo "Neto total". Solo uno de los
    # dos descuentos (normal o textil) queda aplicado — ver
    # core.precios.costo_cotizacion — pero de cara al cliente la etiqueta
    # siempre dice "Descuento", sin distinguir el origen (confirmado con el
    # usuario: no debe decir "Descuento textil" al imprimir); el % que se
    # muestra es el de quien haya ganado.
    if totales["fuente_descuento"] == "textil":
        pct_mostrado = totales["descuento_textil_pct"]
    elif totales["fuente_descuento"] == "manual":
        # Con descuentos puestos a mano (core.precios), el % del total. El
        # detalle por producto en el impreso queda pendiente (Bruno, 2026-11-06).
        pct_mostrado = round(totales["descuento"] / totales["neto"] * 100, 1) if totales["neto"] else 0
    else:
        pct_mostrado = descuento_pct
    etiqueta_descuento = f"Descuento ({pct_mostrado:g}%)"
    fila_neto = (
        f'      <tr class="sub"><td>Neto</td><td>{formatear_clp(totales["neto"])}</td></tr>'
        if totales["descuento"] else ""
    )
    fila_descuento = (
        f'      <tr class="sub"><td>{etiqueta_descuento}</td>'
        f'<td>−{formatear_clp(totales["descuento"])}</td></tr>'
        if totales["descuento"] else ""
    )

    reemplazos = {
        # El <title> es el nombre que el navegador propone al "Guardar como
        # PDF" — ver core/titulo_impresion.py.
        "{{titulo}}":          titulo_impresion(numero, json_dict.get("Nombre", ""),
                                                json_dict.get("Empresa", "")),
        "{{numero}}":          str(numero),
        "{{fecha}}":           json_dict.get("Fecha", ""),
        "{{empresa}}":         json_dict.get("Empresa", ""),
        "{{contacto_email}}":  contacto_email,
        "{{condicion_pago}}":  json_dict.get("Condicion de pago", ""),
        "{{descripcion_bloque}}": descripcion_bloque,
        "{{filas_productos}}": "\n".join(
            [_fila_producto(p, d, kwargs, f) for p, d, f in zip(productos, productos_internos, facturables)]
            + ([_fila_extra("Despacho", despacho)] if despacho else [])
            + ([_fila_extra("Instalación", instalacion)] if instalacion else [])
        ),
        "{{fila_neto}}":       fila_neto,
        "{{fila_descuento}}":  fila_descuento,
        "{{neto_total}}":      formatear_clp(totales["neto_total"]),
        "{{iva_pct}}":         f"{totales['iva_pct']:g}".replace(".", ","),
        "{{iva}}":             formatear_clp(totales["iva"]),
        "{{total}}":           formatear_clp(totales["total"]),
    }
    html = plantilla
    for placeholder, valor in reemplazos.items():
        html = html.replace(placeholder, str(valor))

    destino = carpeta_html() / f"{numero}.html"
    escribir_documento(destino, html)
    return destino
