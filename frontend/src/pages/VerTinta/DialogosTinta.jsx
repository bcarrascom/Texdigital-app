import { useState } from "react";
import { api } from "@/services/api";
import Segmento from "@/components/Segmento/Segmento";
import Campo, { enterGuarda } from "@/components/Campo/Campo";
import DialogoMorph from "@/components/DialogoMorph/DialogoMorph";
import * as fmt from "@/utils/formato";

/* Los diálogos de las tintas (ver core/repositorio_tintas.py): "Tinta nueva"
   (nace del "+" de la tabla), y en la ficha: Registrar compra, Registrar
   consumo, Editar y Eliminar. Python valida todo (nombre repetido, costo,
   que no quede en negativo) y devuelve {error}: se muestra en el diálogo. */

export const UNIDADES = [
  { valor: "litro", etiqueta: "Litros" },
  { valor: "kilo", etiqueta: "Kilos" },
  { valor: "unidad", etiqueta: "Unidades" },
];
const SIMBOLO = { litro: "L", kilo: "kg", unidad: "un." };

const redondear = (n) => Math.round(n * 1000) / 1000;
const numeroONull = (texto) => { const n = parseFloat(texto); return Number.isNaN(n) ? null : n; };

export function hoyIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

/* "dd/mm/aaaa" → "aaaa-mm-dd", para comparar fechas como texto. */
const isoDe = (dma) => { const [d, m, a] = (dma || "").split("/"); return `${a}-${m}-${d}`; };
const dmaDe = (iso) => { const [a, m, d] = (iso || "").split("-"); return `${d}/${m}/${a}`; };

/* Lo que había al terminar el día `iso`, según los movimientos (ya vienen
   ordenados por fecha y con la cantidad de después de cada uno). */
export function stockAl(t, iso) {
  const hasta = (t.movimientos || []).filter((m) => isoDe(m.fecha) <= iso);
  return hasta.length ? hasta[hasta.length - 1].cantidad_nueva : 0;
}

function ErrorDialogo({ texto }) {
  return texto ? <p className="aviso aviso--error" role="alert">{texto}</p> : null;
}

/* Costo total y unitario: se completa uno y el otro se calcula con la cantidad. */
function completarCostos(x, desde) {
  const cantidad = parseFloat(x.cantidad);
  if (!(cantidad > 0)) return x;
  if (desde === "total" && fmt.leerClp(x.total) != null) return { ...x, unitario: fmt.clp(Math.round(fmt.leerClp(x.total) / cantidad)) };
  if (desde === "unitario" && fmt.leerClp(x.unitario) != null) return { ...x, total: fmt.clp(Math.round(fmt.leerClp(x.unitario) * cantidad)) };
  return x;
}

function useCompra(inicial) {
  const [f, setF] = useState(inicial);
  function cambiar(clave, valor) {
    setF((x) => {
      let nuevo = { ...x, [clave]: valor };
      if (clave === "total" || clave === "unitario") nuevo = completarCostos(nuevo, clave);
      if (clave === "cantidad") nuevo = completarCostos(nuevo, fmt.leerClp(x.total) != null ? "total" : "unitario");
      return nuevo;
    });
  }
  const campo = (clave, formato) => ({ value: f[clave], onChange: (e) => cambiar(clave, formato ? formato(e.target.value) : e.target.value) });
  return [f, campo];
}

/* Los campos de una compra: cantidad, fecha, costo total o unitario, proveedor. */
function CamposCompra({ prefijo, campo, errores, simbolo, requerida = true }) {
  return (
    <>
      <div className="fila">
        <Campo id={`${prefijo}-cantidad`} etiqueta={`Cantidad (${simbolo})`} requerido={requerida} invalido={errores.cantidad}>
          <input className="entrada" id={`${prefijo}-cantidad`} type="number" step="0.001" min="0" {...campo("cantidad")} />
        </Campo>
        <Campo id={`${prefijo}-fecha`} etiqueta="Fecha" requerido invalido={errores.fecha}>
          <input className="entrada" id={`${prefijo}-fecha`} type="date" {...campo("fecha")} />
        </Campo>
      </div>
      <div className="fila">
        <Campo id={`${prefijo}-total`} etiqueta="Costo total" requerido={requerida} invalido={errores.costo}>
          <input className="entrada" id={`${prefijo}-total`} type="text" inputMode="numeric" placeholder="$" {...campo("total", fmt.clp)} />
        </Campo>
        <Campo id={`${prefijo}-unitario`} etiqueta={`Costo por ${simbolo}`} invalido={errores.costo}>
          <input className="entrada" id={`${prefijo}-unitario`} type="text" inputMode="numeric" placeholder="$" {...campo("unitario", fmt.clp)} />
        </Campo>
      </div>
    </>
  );
}

// ── Tinta nueva ─────────────────────────────────────────────────────────────

export function DialogoTintaNueva({ abierto, origen, onCerrar, onGuardado }) {
  return (
    <DialogoMorph abierto={abierto} origen={origen} onCerrar={onCerrar}>
      <FormularioTintaNueva onCerrar={onCerrar} onGuardado={onGuardado} />
    </DialogoMorph>
  );
}

/* Nombre y unidad; el stock con que entra es opcional (se registra como su
   primera compra, con su costo). */
function FormularioTintaNueva({ onCerrar, onGuardado }) {
  const [unidad, setUnidad] = useState("litro");
  const [nombre, setNombre] = useState("");
  const [proveedor, setProveedor] = useState("");
  const [f, campo] = useCompra({ cantidad: "", fecha: hoyIso(), total: "", unitario: "" });
  const [errores, setErrores] = useState({});
  const [error, setError] = useState("");

  async function guardar(e) {
    e.preventDefault();
    const cantidad = numeroONull(f.cantidad), total = fmt.leerClp(f.total);
    const conStock = cantidad != null && cantidad !== 0;
    const faltan = { nombre: !nombre.trim(), cantidad: conStock && !(cantidad > 0), costo: conStock && total == null, fecha: conStock && !f.fecha };
    setErrores(faltan);
    if (Object.values(faltan).some(Boolean)) return;
    const res = await api.crear_tinta(nombre.trim(), unidad, proveedor.trim(),
                                      conStock ? cantidad : null, conStock ? total : null, conStock ? f.fecha : null);
    if (res?.error) { setError(res.error); return; }
    onGuardado(res);
  }

  return (
    <form onSubmit={guardar} onKeyDown={enterGuarda}>
      <h2 className="dlg__titulo">Tinta nueva</h2>
      <div className="dlg-inventario__campos">
        <Campo id="dt-nombre" etiqueta="Tinta" requerido invalido={errores.nombre}>
          <input className="entrada" id="dt-nombre" type="text" autoComplete="off" data-autofoco
                 value={nombre} onChange={(e) => { setNombre(e.target.value); setError(""); }} />
        </Campo>
        <div className="fila">
          <Campo id="dt-unidad" etiqueta="Unidad">
            <Segmento opciones={UNIDADES} valor={unidad} onCambiar={setUnidad} etiqueta="Unidad de la tinta" />
          </Campo>
          <Campo id="dt-proveedor" etiqueta="Proveedor">
            <input className="entrada" id="dt-proveedor" type="text" list="lista-proveedores" autoComplete="off" placeholder="Opcional"
                   value={proveedor} onChange={(e) => setProveedor(e.target.value)} />
          </Campo>
        </div>
        <span className="dlg-inventario__sub">Stock inicial</span>
        <CamposCompra prefijo="dt" campo={campo} errores={errores} simbolo={SIMBOLO[unidad]} requerida={false} />
        <ErrorDialogo texto={error} />
      </div>
      <div className="dlg__acciones">
        <button className="btn btn--fantasma btn--chico" type="button" onClick={onCerrar}>Cancelar</button>
        <button className="btn btn--primario btn--chico" type="submit">Guardar</button>
      </div>
    </form>
  );
}

// ── Registrar compra ────────────────────────────────────────────────────────

export function RegistrarCompra({ t, onCerrar, onGuardado }) {
  const [f, campo] = useCompra({ cantidad: "", fecha: hoyIso(), total: "", unitario: "", proveedor: t.proveedor || "", descripcion: "" });
  const [errores, setErrores] = useState({});
  const [error, setError] = useState("");

  async function guardar(e) {
    e.preventDefault();
    const cantidad = numeroONull(f.cantidad), total = fmt.leerClp(f.total);
    const faltan = { cantidad: !(cantidad > 0), costo: total == null, fecha: !f.fecha };
    setErrores(faltan);
    if (Object.values(faltan).some(Boolean)) return;
    const res = await api.registrar_compra_tinta(t.id, cantidad, total, f.fecha, f.proveedor.trim(), f.descripcion.trim());
    if (res?.error) { setError(res.error); return; }
    onGuardado("Compra registrada.");
  }

  return (
    <form onSubmit={guardar} onKeyDown={enterGuarda}>
      <h2 className="dlg__titulo">Registrar compra · {t.nombre}</h2>
      <div className="dlg-ficha__campos">
        <CamposCompra prefijo="rc" campo={campo} errores={errores} simbolo={t.simbolo} />
        <Campo id="rc-proveedor" etiqueta="Proveedor">
          <input className="entrada" id="rc-proveedor" type="text" list="lista-proveedores" autoComplete="off" placeholder="Opcional" {...campo("proveedor")} />
        </Campo>
        <Campo id="rc-descripcion" etiqueta="Descripción">
          <input className="entrada" id="rc-descripcion" type="text" autoComplete="off" placeholder="Opcional" {...campo("descripcion")} />
        </Campo>
        <ErrorDialogo texto={error} />
      </div>
      <div className="dlg__acciones">
        <button className="btn btn--fantasma btn--chico" type="button" onClick={onCerrar}>Cancelar</button>
        <button className="btn btn--primario btn--chico" type="submit">Guardar</button>
      </div>
    </form>
  );
}

// ── Registrar consumo ───────────────────────────────────────────────────────

/* Dos formas de escribir lo mismo: lo que se usó o lo que quedó ese día; se
   completa una y la otra se calcula con lo que había a esa fecha. Se guarda
   siempre lo usado. */
export function RegistrarConsumo({ t, onCerrar, onGuardado }) {
  const [fecha, setFecha] = useState(hoyIso());
  const [usado, setUsado] = useState("");
  const [queda, setQueda] = useState("");
  const [editado, setEditado] = useState(null);   // "usado" | "queda"
  const [descripcion, setDescripcion] = useState("");
  const [invalido, setInvalido] = useState(false);
  const [error, setError] = useState("");
  const habia = fecha ? stockAl(t, fecha) : 0;

  const cantidad = editado === "queda"
    ? (numeroONull(queda) == null ? null : redondear(habia - numeroONull(queda)))
    : numeroONull(usado);
  const excede = cantidad != null && cantidad > habia + 1e-9;
  const preview = cantidad == null ? ""
    : !(cantidad > 0) ? "Lo usado tiene que ser mayor que 0."
    : excede ? `El ${dmaDe(fecha)} había ${fmt.cantidad(habia)} ${t.simbolo}.`
    : `${fmt.cantidad(habia)} → ${fmt.cantidad(redondear(habia - cantidad))} ${t.simbolo}`;

  function cambiarUsado(v) {
    setEditado("usado"); setUsado(v); setInvalido(false); setError("");
    setQueda(numeroONull(v) == null ? "" : String(redondear(habia - numeroONull(v))));
  }
  function cambiarQueda(v) {
    setEditado("queda"); setQueda(v); setInvalido(false); setError("");
    setUsado(numeroONull(v) == null ? "" : String(redondear(habia - numeroONull(v))));
  }
  function cambiarFecha(v) {
    setFecha(v); setError("");
    // Lo escrito se mantiene; el otro campo se recalcula con lo de esa fecha.
    const h = v ? stockAl(t, v) : 0;
    if (editado === "queda" && numeroONull(queda) != null) setUsado(String(redondear(h - numeroONull(queda))));
    else if (numeroONull(usado) != null) setQueda(String(redondear(h - numeroONull(usado))));
  }

  async function guardar(e) {
    e.preventDefault();
    if (!fecha || cantidad == null || !(cantidad > 0) || excede) { setInvalido(true); return; }
    const res = await api.registrar_consumo_tinta(t.id, cantidad, fecha, descripcion.trim());
    if (res?.error) { setError(res.error); return; }
    onGuardado("Consumo registrado.");
  }

  return (
    <form onSubmit={guardar} onKeyDown={enterGuarda}>
      <h2 className="dlg__titulo">Registrar consumo · {t.nombre}</h2>
      <div className="dlg-ficha__campos">
        <Campo id="rcn-fecha" etiqueta="Fecha" requerido>
          <input className="entrada" id="rcn-fecha" type="date" value={fecha} onChange={(e) => cambiarFecha(e.target.value)} />
        </Campo>
        <div className="campo" data-invalido={invalido || excede || undefined}>
          <div className="ajustar__par">
            <div>
              <label className="campo__etiqueta" htmlFor="rcn-usado">Usado ({t.simbolo})</label>
              <input className="entrada" id="rcn-usado" type="number" step="0.001" min="0" data-autofoco
                     value={usado} onChange={(e) => cambiarUsado(e.target.value)} />
            </div>
            <div>
              <label className="campo__etiqueta" htmlFor="rcn-queda">Queda ({t.simbolo})</label>
              <input className="entrada" id="rcn-queda" type="number" step="0.001" min="0"
                     value={queda} onChange={(e) => cambiarQueda(e.target.value)} />
            </div>
          </div>
          <span className="campo__ayuda">{preview}</span>
        </div>
        <Campo id="rcn-descripcion" etiqueta="Descripción">
          <input className="entrada" id="rcn-descripcion" type="text" autoComplete="off" placeholder="Opcional"
                 value={descripcion} onChange={(e) => setDescripcion(e.target.value)} />
        </Campo>
        <ErrorDialogo texto={error} />
      </div>
      <div className="dlg__acciones">
        <button className="btn btn--fantasma btn--chico" type="button" onClick={onCerrar}>Cancelar</button>
        <button className="btn btn--primario btn--chico" type="submit">Guardar</button>
      </div>
    </form>
  );
}

// ── Editar ──────────────────────────────────────────────────────────────────

export function EditarTinta({ t, onCerrar, onGuardado }) {
  const [f, setF] = useState({ nombre: t.nombre || "", unidad: t.unidad || "litro", proveedor: t.proveedor || "" });
  const [errorNombre, setErrorNombre] = useState(false);
  const [error, setError] = useState("");
  const set = (clave, valor) => { setF((x) => ({ ...x, [clave]: valor })); setError(""); };

  async function guardar(e) {
    e.preventDefault();
    setErrorNombre(!f.nombre.trim());
    if (!f.nombre.trim()) return;
    const res = await api.editar_tinta(t.id, f.nombre.trim(), f.unidad, f.proveedor.trim());
    if (res?.error) { setError(res.error); return; }
    onGuardado("Tinta actualizada.");
  }

  return (
    <form onSubmit={guardar} onKeyDown={enterGuarda}>
      <h2 className="dlg__titulo">Editar tinta · {t.nombre}</h2>
      <div className="dlg-ficha__campos">
        <Campo id="et-nombre" etiqueta="Tinta" requerido invalido={errorNombre}>
          <input className="entrada" id="et-nombre" type="text" autoComplete="off" data-autofoco
                 value={f.nombre} onChange={(e) => set("nombre", e.target.value)} />
        </Campo>
        <div className="fila">
          <Campo id="et-unidad" etiqueta="Unidad">
            <Segmento opciones={UNIDADES} valor={f.unidad} onCambiar={(v) => set("unidad", v)} etiqueta="Unidad de la tinta" />
          </Campo>
          <Campo id="et-proveedor" etiqueta="Proveedor">
            <input className="entrada" id="et-proveedor" type="text" list="lista-proveedores" autoComplete="off" placeholder="Opcional"
                   value={f.proveedor} onChange={(e) => set("proveedor", e.target.value)} />
          </Campo>
        </div>
        <ErrorDialogo texto={error} />
      </div>
      <div className="dlg__acciones">
        <button className="btn btn--fantasma btn--chico" type="button" onClick={onCerrar}>Cancelar</button>
        <button className="btn btn--primario btn--chico" type="submit">Guardar</button>
      </div>
    </form>
  );
}

// ── Borrar un movimiento ────────────────────────────────────────────────────

export function BorrarMovimiento({ t, mov, onCerrar, onBorrado }) {
  const [error, setError] = useState("");
  if (!mov) return null;
  const que = mov.tipo === "compra" ? "la compra" : "el consumo";

  async function borrar() {
    const res = await api.eliminar_movimiento_tinta(t.id, mov.id);
    if (res?.error) { setError(res.error); return; }
    onBorrado();
  }

  return (
    <>
      <h2 className="dlg__titulo">¿Borrar este movimiento?</h2>
      <p className="dlg__texto">
        Se borra {que} del {mov.fecha} ({fmt.cantidad(mov.cantidad)} {t.simbolo}). La cantidad y el costo de la tinta se
        recalculan, y también los reportes desde ese mes.
      </p>
      <ErrorDialogo texto={error} />
      <div className="dlg__acciones">
        <button className="btn btn--fantasma btn--chico" type="button" onClick={onCerrar}>Cancelar</button>
        <button className="btn btn--peligro btn--chico" type="button" data-autofoco onClick={borrar}>Borrar</button>
      </div>
    </>
  );
}

// ── Eliminar ────────────────────────────────────────────────────────────────

/* Igual que un material: tipear el nombre exacto. */
export function EliminarTinta({ t, onCerrar, onEliminar }) {
  const [texto, setTexto] = useState("");
  const coincide = texto === t.nombre;
  return (
    <>
      <h2 className="dlg__titulo">¿Eliminar esta tinta?</h2>
      <p className="dlg__texto">
        La tinta “{t.nombre}” se borra para siempre, con todas sus compras y consumos. Los reportes de meses cerrados la
        conservan; los que se calculen desde ahora, no. No se puede deshacer.
      </p>
      <div className="dlg-ficha__campos">
        <Campo id="confirmar-tinta" etiqueta="Escribe el nombre de la tinta para confirmar">
          <input className="entrada" id="confirmar-tinta" type="text" autoComplete="off" data-autofoco
                 value={texto} onChange={(e) => setTexto(e.target.value)}
                 onKeyDown={(e) => { if (e.key === "Enter" && coincide) { e.preventDefault(); onEliminar(); } }} />
        </Campo>
      </div>
      <div className="dlg__acciones">
        <button className="btn btn--fantasma btn--chico" type="button" onClick={onCerrar}>Cancelar</button>
        <button className="btn btn--peligro btn--chico" type="button" disabled={!coincide} onClick={onEliminar}>Eliminar</button>
      </div>
    </>
  );
}
