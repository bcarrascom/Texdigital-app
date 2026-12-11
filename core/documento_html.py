"""
core/documento_html.py
Escribe en disco los HTML que arma la app para imprimir (cotización, OP,
guía de despacho: ver core/presentar_*.py).

Reporte del administrador (2026-12-11): en su Mac, con Safari, "Guardar y
abrir" guardaba la cotización pero no la abría, y Imprimir sí. Al guardar
una cotización nueva salen dos cosas casi juntas: Safari abre
Cotizaciones/HTML/N.html, y el aviso de cotización nueva (ui/api_correos.py)
vuelve a armar ese mismo archivo para sacarle el PDF. `write_text` lo vacía
y después lo escribe, y Safari, que lo lee mientras tanto, se encuentra con
un archivo vacío. Por eso:
  · si el archivo ya tiene ese mismo HTML, no se toca;
  · si cambió, se escribe a un temporal y se reemplaza de una vez: quien lo
    esté leyendo ve el de antes o el nuevo, nunca uno vacío o a medias.
"""

import os
import tempfile
from pathlib import Path


def escribir(destino: Path, html: str) -> Path:
    destino = Path(destino)
    datos = html.encode("utf-8")
    try:
        if destino.read_bytes() == datos:
            return destino
    except OSError:
        pass
    destino.parent.mkdir(parents=True, exist_ok=True)
    # Un nombre propio por cada escritura (dos hilos pueden armar el mismo
    # documento a la vez), y con "~…tmp", que Dropbox no sincroniza.
    fd, temporal = tempfile.mkstemp(dir=destino.parent, prefix="~", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(datos)
        try:
            os.replace(temporal, destino)
        except PermissionError:
            # Windows no deja reemplazar un archivo que otro programa tiene
            # abierto sin permiso de borrarlo: ahí se escribe como antes.
            os.unlink(temporal)
            destino.write_bytes(datos)
    except BaseException:
        try:
            os.unlink(temporal)
        except OSError:
            pass
        raise
    return destino
