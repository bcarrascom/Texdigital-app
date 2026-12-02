"""
core/repositorio_tintas.py
Tintas de Inventario (pedido de Bruno, 2026-12-01): la tercera clase de
stock, junto a los rollos de tela y los materiales. No se consumen solas al
aprobar una OP: los usuarios registran a mano lo que compran y lo que gastan,
para que el reporte mensual tenga los números correctos para el SII.

Se valorizan a COSTO, no a precio de venta (decisión de Bruno, 2026-12-01):
la tinta no se vende por separado. Cada compra guarda lo que se pagó, y la
tinta tiene un costo promedio ponderado: lo que se consume vale lo que
cuesta en promedio en ese momento, y lo que queda, también. Así, en cada mes,
valor inicial + compras − usado da exacto el valor restante.

La unidad la elige cada tinta (decisión de Bruno): litros, kilos o unidades.

Un JSON por tinta en Inventario/Tintas/, con sus movimientos:

    {"id", "nombre", "unidad", "proveedor",
     "movimientos": [{"id", "fecha", "tipo": "compra" | "consumo",
                      "cantidad", "costo_total" (compra), "proveedor" (compra),
                      "descripcion", "registrado"}]}

A diferencia de los materiales, no se guarda la cantidad ni el costo: se
calculan siempre recorriendo los movimientos por fecha (ver recorrer). Es
porque la fecha se elige: lo normal es registrar a comienzos de mes lo que
se gastó el mes anterior, y un movimiento con fecha anterior a otros cambia
la cantidad y el costo de todo lo que viene después. Por lo mismo, cualquier
movimiento se puede borrar, no solo el último: lo que sigue se recalcula.
Lo único que no se permite es que la cantidad quede negativa en algún
momento (gastar tinta que todavía no se compró).
"""

import json
import uuid
from datetime import date, datetime
from pathlib import Path

from core.rutas import DATOS, _detectar_dropbox

UNIDADES = {"litro": "L", "kilo": "kg", "unidad": "un."}
TIPOS = ("compra", "consumo")
_EPSILON = 1e-9


def _ruta_base() -> Path:
    """La carpeta de Inventario, propia de este módulo (mismo criterio que
    core.repositorio_materiales._ruta_base)."""
    dropbox = _detectar_dropbox()
    if dropbox:
        return dropbox / "SGTD" / "Inventario"
    return DATOS / "Inventario"


def carpeta_tintas() -> Path:
    p = _ruta_base() / "Tintas"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _escribir(t: dict) -> None:
    t["movimientos"] = _ordenados(t.get("movimientos") or [])
    (carpeta_tintas() / f"{t['id']}.json").write_text(
        json.dumps(t, ensure_ascii=False, indent=2), encoding="utf-8")


def _leer(ruta: Path) -> dict | None:
    try:
        t = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    t.setdefault("unidad", "litro")
    t.setdefault("proveedor", "")
    t.setdefault("movimientos", [])
    return t


def _fecha(texto) -> date | None:
    try:
        return datetime.strptime(texto or "", "%d/%m/%Y").date()
    except (ValueError, TypeError):
        return None


def fecha_dma(fecha) -> str:
    """dd/mm/aaaa desde dd/mm/aaaa, aaaa-mm-dd (un <input type=date>) o
    nada (hoy). Una fecha que no se entiende es un error, no hoy."""
    if not fecha:
        return date.today().strftime("%d/%m/%Y")
    texto = str(fecha).strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(texto, formato).strftime("%d/%m/%Y")
        except ValueError:
            pass
    raise ValueError("La fecha no es válida.")


def _ordenados(movimientos: list[dict]) -> list[dict]:
    """Por fecha y, en un mismo día, en el orden en que se registraron."""
    return sorted(movimientos, key=lambda m: (_fecha(m.get("fecha")) or date.min, m.get("registrado", "")))


# ── Cálculo ──────────────────────────────────────────────────────────────────

def recorrer(movimientos: list[dict]) -> tuple[list[dict], dict]:
    """Recorre los movimientos por fecha y devuelve (movimientos con lo que
    pasó en cada uno, estado final {"cantidad", "costo_unitario",
    "negativo"}). Cada movimiento sale con:
      cantidad_anterior / cantidad_nueva   lo que había antes y después;
      costo_unitario   en una compra, lo que se pagó por unidad; en un
                       consumo, el costo promedio con que se valoriza;
      valor            lo que se pagó (compra) o lo que vale lo gastado
                       (consumo);
      costo_promedio   el costo promedio después del movimiento.
    "negativo" es la fecha del primer movimiento que dejó la cantidad bajo
    cero, o None. El costo promedio es None hasta la primera compra."""
    cantidad, costo = 0.0, None
    negativo = None
    salida = []
    for m in _ordenados(movimientos):
        c = float(m.get("cantidad") or 0.0)
        anterior = cantidad
        e = dict(m)
        if m.get("tipo") == "compra":
            total = float(m.get("costo_total") or 0.0)
            # Promedio ponderado: lo que valía lo que había más lo que se pagó,
            # dividido por la cantidad nueva.
            base = max(cantidad, 0.0) if costo is not None else 0.0
            cantidad += c
            nueva_base = base + c
            costo = ((costo or 0.0) * base + total) / nueva_base if nueva_base > _EPSILON else costo
            e["costo_unitario"] = total / c if c else None
            e["valor"] = total
        else:
            cantidad -= c
            e["costo_unitario"] = costo
            e["valor"] = c * (costo or 0.0)
        cantidad = round(cantidad, 6)
        if cantidad < -_EPSILON and negativo is None:
            negativo = m.get("fecha")
        e["cantidad_anterior"] = round(anterior, 3)
        e["cantidad_nueva"] = round(cantidad, 3)
        e["costo_promedio"] = costo
        salida.append(e)
    return salida, {"cantidad": round(cantidad, 3), "costo_unitario": costo, "negativo": negativo}


def con_estado(t: dict | None) -> dict | None:
    """La tinta con lo que se calcula de sus movimientos: cantidad,
    costo_unitario (promedio), valor (cantidad × costo), los movimientos con
    su detalle (ver recorrer) y lo de este mes."""
    if t is None:
        return None
    movimientos, estado = recorrer(t.get("movimientos") or [])
    hoy = date.today()
    del_mes = [m for m in movimientos if (f := _fecha(m.get("fecha"))) and (f.year, f.month) == (hoy.year, hoy.month)]
    return {
        **t,
        "movimientos": movimientos,
        "simbolo": UNIDADES.get(t.get("unidad"), "L"),
        "cantidad": estado["cantidad"],
        "costo_unitario": estado["costo_unitario"],
        "valor": None if estado["costo_unitario"] is None else round(estado["cantidad"] * estado["costo_unitario"], 2),
        "comprado_mes": round(sum(m["cantidad"] for m in del_mes if m["tipo"] == "compra"), 3),
        "usado_mes": round(sum(m["cantidad"] for m in del_mes if m["tipo"] == "consumo"), 3),
    }


def resumen_periodo(t: dict, inicio: date, fin: date) -> dict:
    """Lo de un mes (o cualquier período) para el reporte: inicial,
    comprado, usado y restante, en cantidad y en pesos a costo. Siempre
    inicial + comprado − usado = restante, en las dos."""
    r = {"inicial": 0.0, "valor_inicial": 0.0, "ingresado": 0.0, "valor_ingresado": 0.0,
         "usado": 0.0, "valor_usado": 0.0, "restante": 0.0, "valor_restante": 0.0}
    movimientos, _ = recorrer(t.get("movimientos") or [])
    cantidad, costo = 0.0, None
    for m in movimientos:
        f = _fecha(m.get("fecha"))
        if f is None or f > fin:
            break
        if f >= inicio:
            if m["tipo"] == "compra":
                r["ingresado"] += m["cantidad"]
                r["valor_ingresado"] += m["valor"]
            else:
                r["usado"] += m["cantidad"]
                r["valor_usado"] += m["valor"]
        else:
            r["inicial"] = m["cantidad_nueva"]
            r["valor_inicial"] = m["cantidad_nueva"] * (m["costo_promedio"] or 0.0)
        cantidad, costo = m["cantidad_nueva"], m["costo_promedio"]
    r["restante"] = cantidad
    r["valor_restante"] = cantidad * (costo or 0.0)
    return r


# ── Leer ─────────────────────────────────────────────────────────────────────

def listar_tintas() -> list[dict]:
    """Todas, alfabético por nombre, tal como están guardadas (sin calcular)."""
    tintas = [t for archivo in carpeta_tintas().glob("*.json") if (t := _leer(archivo))]
    return sorted(tintas, key=lambda t: t.get("nombre", "").strip().lower())


def obtener_tinta(id_: str) -> dict | None:
    return _leer(carpeta_tintas() / f"{id_}.json")


def _buscar_por_nombre(nombre: str, salvo: str | None = None) -> dict | None:
    clave = (nombre or "").strip().lower()
    return next((t for t in listar_tintas()
                 if t.get("nombre", "").strip().lower() == clave and t["id"] != salvo), None)


# ── Escribir ─────────────────────────────────────────────────────────────────

def _validar_datos(nombre: str, unidad: str, salvo: str | None = None) -> tuple[str, str]:
    nombre = (nombre or "").strip()
    if not nombre:
        raise ValueError("Falta el nombre de la tinta.")
    if _buscar_por_nombre(nombre, salvo):
        raise ValueError(f"Ya hay una tinta que se llama «{nombre}».")
    if unidad not in UNIDADES:
        raise ValueError("La unidad no es válida.")
    return nombre, unidad


def crear_tinta(nombre: str, unidad: str = "litro", proveedor: str = "") -> dict:
    nombre, unidad = _validar_datos(nombre, unidad)
    t = {"id": uuid.uuid4().hex, "nombre": nombre, "unidad": unidad,
         "proveedor": (proveedor or "").strip(), "movimientos": []}
    _escribir(t)
    return t


def editar_tinta(id_: str, nombre: str, unidad: str, proveedor: str = "") -> dict | None:
    t = obtener_tinta(id_)
    if t is None:
        return None
    t["nombre"], t["unidad"] = _validar_datos(nombre, unidad, salvo=id_)
    t["proveedor"] = (proveedor or "").strip()
    _escribir(t)
    return t


def cantidad_positiva(cantidad) -> float:
    try:
        c = round(float(cantidad), 3)
    except (TypeError, ValueError):
        c = 0.0
    if c <= 0:
        raise ValueError("La cantidad tiene que ser mayor que 0.")
    return c


def _guardar_si_no_queda_negativa(t: dict, movimientos: list[dict]) -> None:
    _, estado = recorrer(movimientos)
    if estado["negativo"]:
        raise ValueError(
            f"Así la tinta quedaría en negativo el {estado['negativo']}: "
            "se estaría gastando más de lo que se había comprado hasta ese día.")
    t["movimientos"] = movimientos
    _escribir(t)


def _movimiento(tipo: str, cantidad: float, fecha, descripcion: str, **extra) -> dict:
    return {"id": uuid.uuid4().hex, "fecha": fecha_dma(fecha), "tipo": tipo, "cantidad": cantidad,
            "descripcion": (descripcion or "").strip(),
            "registrado": datetime.now().isoformat(timespec="microseconds"), **extra}


def registrar_compra(id_: str, cantidad, costo_total=None, fecha=None, proveedor: str = "",
                     descripcion: str = "", costo_unitario=None) -> dict | None:
    """Una compra: suma la cantidad y entra al costo promedio. El costo es
    obligatorio (sin él no hay cómo valorizar la tinta); se da el total o el
    unitario. La tinta guarda el proveedor como sugerencia para la próxima."""
    t = obtener_tinta(id_)
    if t is None:
        return None
    c = cantidad_positiva(cantidad)
    if costo_total is None and costo_unitario is not None:
        costo_total = float(costo_unitario) * c
    try:
        total = float(costo_total)
    except (TypeError, ValueError):
        raise ValueError("Falta el costo de la compra.") from None
    if total < 0:
        raise ValueError("El costo no puede ser negativo.")
    proveedor = (proveedor or "").strip()
    if proveedor:
        t["proveedor"] = proveedor
    mov = _movimiento("compra", c, fecha, descripcion, costo_total=round(total, 2), proveedor=proveedor)
    _guardar_si_no_queda_negativa(t, (t.get("movimientos") or []) + [mov])
    return t


def registrar_consumo(id_: str, cantidad, fecha=None, descripcion: str = "") -> dict | None:
    """Lo que se gastó: resta la cantidad a costo promedio. No deja gastar
    más de lo que había comprado hasta esa fecha."""
    t = obtener_tinta(id_)
    if t is None:
        return None
    mov = _movimiento("consumo", cantidad_positiva(cantidad), fecha, descripcion)
    _guardar_si_no_queda_negativa(t, (t.get("movimientos") or []) + [mov])
    return t


def eliminar_movimiento(id_: str, id_movimiento: str) -> dict | None:
    """Borra un movimiento cualquiera (ver docstring del módulo). No deja
    borrar una compra de la que ya se gastó: la tinta quedaría en negativo."""
    t = obtener_tinta(id_)
    if t is None:
        return None
    movimientos = [m for m in t.get("movimientos") or [] if m.get("id") != id_movimiento]
    if len(movimientos) == len(t.get("movimientos") or []):
        return None
    _guardar_si_no_queda_negativa(t, movimientos)
    return t


def fecha_de_movimiento(id_: str, id_movimiento: str) -> str | None:
    t = obtener_tinta(id_)
    return next((m.get("fecha") for m in (t or {}).get("movimientos", []) if m.get("id") == id_movimiento), None)


def eliminar_tinta(id_: str) -> bool:
    ruta = carpeta_tintas() / f"{id_}.json"
    if not ruta.exists():
        return False
    ruta.unlink()
    return True
