"""
core/navegador.py
Abre en el navegador los HTML que arma la app para imprimir (cotización,
OP, guía de despacho).

En Windows basta `webbrowser.open`: Edge y Chrome abren una pestaña en la
ventana que ya está abierta.

En el Mac no (reporte de un usuario, 2026-11-20): `webbrowser.open` le pasa
el archivo al navegador por LaunchServices, y el navegador decide dónde
abrirlo. Safari abre los archivos en una ventana nueva, y Chrome también
cuando su última ventana está en otro escritorio (Spaces) que la app, p.
ej. si la app está en pantalla completa. Por eso, en el Mac, se le pide
por AppleScript al navegador por defecto que abra una pestaña nueva en su
ventana de adelante. macOS pide permiso una vez por navegador ("…quiere
controlar Google Chrome"); si se niega, o el navegador no es Safari ni uno
de los basados en Chromium, o algo falla, se abre como antes.

Se abre en un hilo aparte: mientras macOS espera la respuesta al permiso,
la pantalla de la app no queda esperando.

Reporte del administrador (2026-12-11): en su Mac, "Guardar y abrir" guardaba
la cotización pero no abría nada. Ningún AppleScript tenía tiempo límite: si
osascript se quedaba esperando (p. ej. el aviso de permiso de macOS, que
puede quedar detrás de otra ventana o en otro escritorio), no se abría nada
y tampoco se llegaba a abrir como antes. Ahora cada AppleScript tiene un
tiempo límite, y pasado ese tiempo se abre como antes. Cada intento queda en
SistemaGestion_navegador.log, en la carpeta temporal ($TMPDIR en el Mac).
"""

import subprocess
import sys
import tempfile
import threading
import webbrowser
from datetime import datetime
from pathlib import Path

# Segundos que se espera a cada AppleScript. El de la pestaña es más largo:
# la primera vez espera a que se responda el permiso de macOS.
_ESPERA_POR_DEFECTO = 10
_ESPERA_PESTANA = 20

_LOG_MAX = 200_000   # bytes: pasado eso, el log parte de nuevo

_SAFARI = {"com.apple.Safari", "com.apple.SafariTechnologyPreview"}

# Los basados en Chromium tienen el mismo diccionario de AppleScript que
# Chrome (window, tab, active tab index).
_CHROMIUM = {
    "com.google.Chrome",
    "com.google.Chrome.beta",
    "com.google.Chrome.dev",
    "com.google.Chrome.canary",
    "org.chromium.Chromium",
    "com.brave.Browser",
    "com.microsoft.edgemac",
    "com.vivaldi.Vivaldi",
}

# El navegador por defecto es el que abre los enlaces https (no el que
# abre los .html, que puede ser un editor).
_SCRIPT_POR_DEFECTO = '''
use AppleScript version "2.4"
use framework "AppKit"
use scripting additions
set enlace to current application's NSURL's URLWithString:"https://example.com"
set app_url to (current application's NSWorkspace's sharedWorkspace())'s URLForApplicationToOpenURL:enlace
if app_url is missing value then return ""
return ((current application's NSBundle's bundleWithURL:app_url)'s bundleIdentifier()) as text
'''

# Cada script recibe la URL como argumento (nunca se escribe dentro del
# script) y devuelve "ok" si abrió la pestaña. Con el navegador cerrado
# devuelve "cerrado": al abrirlo, el navegador abre su propia ventana, y
# una pestaña nuestra quedaría al lado de una vacía; ahí basta abrirlo
# como siempre, con la URL.
_SCRIPT_SAFARI = '''
on run argv
    set u to item 1 of argv
    if application id "{id}" is not running then return "cerrado"
    tell application id "{id}"
        if (count of windows) is 0 then
            make new document with properties {{URL:u}}
        else
            tell front window
                set current tab to (make new tab at end of tabs with properties {{URL:u}})
            end tell
        end if
        activate
    end tell
    return "ok"
end run
'''

_SCRIPT_CHROMIUM = '''
on run argv
    set u to item 1 of argv
    if application id "{id}" is not running then return "cerrado"
    tell application id "{id}"
        if (count of windows) is 0 then
            make new window
            set URL of active tab of front window to u
        else
            tell front window
                make new tab at end of tabs with properties {{URL:u}}
                set active tab index to (count of tabs)
            end tell
        end if
        activate
    end tell
    return "ok"
end run
'''


def ruta_log() -> Path:
    return Path(tempfile.gettempdir()) / "SistemaGestion_navegador.log"


def _registrar(texto: str) -> None:
    """Anota una línea en el log. Nunca falla: abrir el documento importa más."""
    try:
        ruta = ruta_log()
        modo = "w" if ruta.exists() and ruta.stat().st_size > _LOG_MAX else "a"
        with ruta.open(modo, encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {texto}\n")
    except Exception:
        pass


def _osascript(script: str, *args: str, espera: float = _ESPERA_POR_DEFECTO) -> str | None:
    """Corre un AppleScript y devuelve lo que imprime, o None si falló
    (p. ej. el permiso negado: error -1743) o tardó más de `espera`
    segundos (subprocess.run cierra osascript, y lo que iba a hacer ya no
    se hace: no queda una pestaña de más)."""
    try:
        r = subprocess.run(["osascript", "-", *args], input=script,
                           capture_output=True, text=True, timeout=espera)
    except subprocess.TimeoutExpired:
        _registrar(f"osascript no respondió en {espera:g} s")
        return None
    except OSError as e:
        _registrar(f"osascript no se pudo correr: {e}")
        return None
    if r.returncode != 0:
        _registrar(f"osascript salió con {r.returncode}: {(r.stderr or '').strip()}")
        return None
    return (r.stdout or "").strip()


def _navegador_por_defecto() -> str:
    return _osascript(_SCRIPT_POR_DEFECTO) or ""


def _script_pestana(bundle_id: str) -> str | None:
    if bundle_id in _SAFARI:
        return _SCRIPT_SAFARI.format(id=bundle_id)
    if bundle_id in _CHROMIUM:
        return _SCRIPT_CHROMIUM.format(id=bundle_id)
    return None


def _abrir_en_pestana_mac(url: str) -> bool:
    navegador = _navegador_por_defecto()
    script = _script_pestana(navegador)
    if script is None:
        _registrar(f"navegador por defecto: {navegador or '(ninguno)'}, sin pestaña por AppleScript")
        return False
    resultado = _osascript(script, url, espera=_ESPERA_PESTANA)
    _registrar(f"navegador por defecto: {navegador}, pestaña: {resultado}")
    return resultado == "ok"


def _abrir_como_siempre(url: str) -> None:
    try:
        if webbrowser.open(url):
            return
        _registrar("webbrowser.open no encontró cómo abrir")
    except Exception as e:
        _registrar(f"webbrowser.open falló: {e!r}")
    # En el Mac, el último recurso es `open`, lo mismo que un doble clic
    # en el Finder.
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["open", url], capture_output=True, text=True, timeout=15)
            _registrar(f"open salió con {r.returncode}: {(r.stderr or '').strip()}")
        except Exception as e:
            _registrar(f"open falló: {e!r}")


def _abrir(url: str) -> None:
    if sys.platform == "darwin":
        _registrar(f"abrir {url}")
        try:
            if _abrir_en_pestana_mac(url):
                return
        except Exception as e:
            _registrar(f"pestaña por AppleScript falló: {e!r}")
    _abrir_como_siempre(url)


def abrir_html(ruta: Path) -> None:
    """Abre `ruta` (un HTML local) en el navegador por defecto, en una
    pestaña de la ventana que ya está abierta."""
    url = Path(ruta).resolve().as_uri()
    threading.Thread(target=_abrir, args=(url,), daemon=True).start()
