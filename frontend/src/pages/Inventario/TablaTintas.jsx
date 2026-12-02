import { memo, useRef } from "react";
import IconoFlecha from "@/assets/svg/arrow-down.svg?react";
import { useRecordado, useScrollRecordado } from "./memoria";
import * as fmt from "@/utils/formato";

/* La tabla de tintas (ver core/repositorio_tintas.py): se registran a mano y
   se valorizan a costo. Un click en la fila abre la tinta (VerTinta), donde se
   registran las compras y los consumos.

   Orden por columna, igual que la de materiales: click en un encabezado cicla
   ascendente → descendente → el de siempre (alfabético). */

const COLUMNAS = [
  ["tinta", "Tinta", "tinta"],
  ["proveedor", "Proveedor", "proveedor"],
  ["cantidad", "Cantidad", "cantidad"],
  ["costo_unitario", "Costo", "costo por unidad"],
  ["usado_mes", "Este mes", "usado este mes"],
];
const POR_DEFECTO = { columna: "tinta", direccion: "asc" };

function siguienteOrden(actual, columna) {
  if (actual.columna !== columna) return { columna, direccion: "asc" };
  if (columna === "tinta") return { columna, direccion: actual.direccion === "asc" ? "desc" : "asc" };
  return actual.direccion === "asc" ? { columna, direccion: "desc" } : POR_DEFECTO;
}

function valorDe(t, columna) {
  if (columna === "tinta") return (t.nombre || "").trim().toLowerCase();
  if (columna === "proveedor") return (t.proveedor || "").trim().toLowerCase() || null;
  return t[columna];
}

function ordenar(lista, { columna, direccion }) {
  const signo = direccion === "desc" ? -1 : 1;
  return lista.slice().sort((a, b) => {
    const va = valorDe(a, columna), vb = valorDe(b, columna);
    if (va == null && vb == null) return 0;
    if (va == null) return 1;
    if (vb == null) return -1;
    return (typeof va === "string" ? va.localeCompare(vb, "es") : va - vb) * signo;
  });
}

export default memo(function TablaTintas({ tintas, onAbrir, botonNuevo, onNuevo }) {
  const [buscar, setBuscar] = useRecordado("tintas", "buscar", "");
  const [orden, setOrden] = useRecordado("tintas", "orden", POR_DEFECTO);
  const raiz = useRef(null);
  useScrollRecordado("tintas", raiz);
  const filtro = buscar.trim().toLowerCase();
  const filas = ordenar(filtro ? tintas.filter((t) => (t.nombre || "").toLowerCase().includes(filtro)) : tintas, orden);
  const enDefecto = orden.columna === POR_DEFECTO.columna && orden.direccion === POR_DEFECTO.direccion;

  return (
    <>
      <div className="barra-inventario" ref={raiz}>
        <input className="entrada" type="search" placeholder="Buscar tinta…"
               value={buscar} onChange={(e) => setBuscar(e.target.value)} />
        <button ref={botonNuevo} className="btn-nuevo" type="button" title="Tinta nueva" onClick={onNuevo}>+</button>
      </div>
      <div className="tabla-caja">
        <table className="tabla tabla-tintas">
          <thead>
            <tr>
              {COLUMNAS.map(([col, texto, aria]) => {
                const cambiar = () => setOrden((o) => siguienteOrden(o, col));
                return (
                  <th key={col} tabIndex={0} role="button" aria-label={`Ordenar por ${aria}`}
                      className={col === "tinta" || col === "proveedor" ? undefined : "num"}
                      data-orden-activa={!enDefecto && orden.columna === col ? "" : undefined}
                      data-orden-dir={orden.direccion} onClick={cambiar}
                      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); cambiar(); } }}>
                    {texto}<IconoFlecha className="th-orden__flecha" aria-hidden="true" />
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {filas.map((t) => <FilaTinta key={t.id} t={t} onAbrir={() => onAbrir(t.id)} />)}
          </tbody>
        </table>
        {!filas.length && <p className="estado-vacio">{filtro ? "Ninguna tinta coincide con la búsqueda." : "No hay tintas guardadas todavía."}</p>}
      </div>
    </>
  );
});

function FilaTinta({ t, onAbrir }) {
  const u = t.simbolo;
  return (
    <tr tabIndex={0} onClick={onAbrir}
        onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onAbrir(); } }}>
      <td>{t.nombre}</td>
      <td>{t.proveedor || <span className="sin-dato">—</span>}</td>
      <td className="num">{fmt.cantidad(t.cantidad)} {u}</td>
      <td>
        <div className="celda-combo celda-combo--plata">
          {t.costo_unitario == null ? <span className="celda-combo__principal sin-dato">—</span> : (
            <>
              <span className="celda-combo__principal">{fmt.pesos(t.costo_unitario)}/{u}</span>
              <span className="celda-combo__detalle">{fmt.pesos(t.valor)} en stock</span>
            </>
          )}
        </div>
      </td>
      <td>
        <div className="celda-combo celda-combo--plata">
          <span className="celda-combo__principal">{t.usado_mes ? `${fmt.cantidad(t.usado_mes)} ${u} usados` : <span className="sin-dato">—</span>}</span>
          {t.comprado_mes > 0 && <span className="celda-combo__detalle">{fmt.cantidad(t.comprado_mes)} {u} comprados</span>}
        </div>
      </td>
    </tr>
  );
}
