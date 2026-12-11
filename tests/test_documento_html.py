"""Tests de core/documento_html.py: el HTML de un documento nunca queda vacío
ni a medias mientras otro (Safari, en el Mac) lo está abriendo."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import documento_html


class EscribirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.carpeta = Path(self._tmp.name)
        self.destino = self.carpeta / "HTML" / "1005.html"

    def tearDown(self):
        self._tmp.cleanup()

    def test_escribe_y_crea_la_carpeta(self):
        documento_html.escribir(self.destino, "<p>Cotización</p>")
        self.assertEqual(self.destino.read_text(encoding="utf-8"), "<p>Cotización</p>")

    def test_mismo_html_no_toca_el_archivo(self):
        """El aviso de cotización nueva vuelve a armar el HTML que "Guardar y
        abrir" acaba de abrir: si es el mismo, el archivo no se reescribe."""
        documento_html.escribir(self.destino, "<p>1005</p>")
        with mock.patch.object(documento_html.os, "replace") as reemplazar, \
             mock.patch.object(documento_html.tempfile, "mkstemp") as temporal:
            documento_html.escribir(self.destino, "<p>1005</p>")
        reemplazar.assert_not_called()
        temporal.assert_not_called()

    def test_si_cambio_lo_reemplaza_de_una_vez(self):
        documento_html.escribir(self.destino, "<p>antes</p>")
        with mock.patch.object(documento_html.os, "replace", wraps=os.replace) as reemplazar:
            documento_html.escribir(self.destino, "<p>después</p>")
        reemplazar.assert_called_once()
        self.assertEqual(self.destino.read_text(encoding="utf-8"), "<p>después</p>")

    def test_no_deja_temporales(self):
        documento_html.escribir(self.destino, "a")
        documento_html.escribir(self.destino, "b")
        self.assertEqual([p.name for p in self.destino.parent.iterdir()], ["1005.html"])

    def test_archivo_abierto_en_windows_se_escribe_como_antes(self):
        documento_html.escribir(self.destino, "a")
        with mock.patch.object(documento_html.os, "replace", side_effect=PermissionError):
            documento_html.escribir(self.destino, "b")
        self.assertEqual(self.destino.read_text(encoding="utf-8"), "b")
        self.assertEqual([p.name for p in self.destino.parent.iterdir()], ["1005.html"])


if __name__ == "__main__":
    unittest.main()
