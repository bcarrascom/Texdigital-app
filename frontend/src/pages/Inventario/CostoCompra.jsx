import Campo from "@/components/Campo/Campo";
import * as fmt from "@/utils/formato";

/* El costo de una compra (rollo, material o tinta), pedido de Bruno
   (2026-12-03): por unidad y total, uno al lado del otro. Se escribe
   cualquiera de los dos y, con una cantidad válida, el otro se calcula.

   Se guarda solo lo que escribió el usuario ({escrito, texto}); el otro se
   calcula al dibujar. Así, si después cambia la cantidad, lo escrito se queda
   y lo calculado se rehace, y lo que se guarda sale de lo escrito sin
   redondear (un costo por unidad de $239,25 no pasa por $239). */

export const COSTO_VACIO = { escrito: null, texto: "" };

/* {escrito: "total", texto: "$450.000"} para un costo ya guardado. */
export const costoTotalInicial = (total) => (total ? { escrito: "total", texto: fmt.clp(total) } : COSTO_VACIO);

/* Los dos costos en números, o null el que no se puede saber todavía. */
export function costos(costo, cantidad) {
  const q = parseFloat(cantidad);
  const valida = q > 0;
  if (costo.escrito === "unitario") {
    const u = fmt.leerClpDecimal(costo.texto);
    return { unitario: u, total: u != null && valida ? u * q : null };
  }
  if (costo.escrito === "total") {
    const t = fmt.leerClp(costo.texto);
    return { total: t, unitario: t != null && valida ? t / q : null };
  }
  return { unitario: null, total: null };
}

/* `unidad`: la palabra que va en "Costo por …" (metro, unidad, litro…). */
export default function CostoCompra({ prefijo, costo, onCambiar, cantidad, unidad, requerido, invalido }) {
  const { unitario, total } = costos(costo, cantidad);
  const unitarioTexto = costo.escrito === "unitario" ? costo.texto : unitario == null ? "" : fmt.pesosDecimal(unitario);
  const totalTexto = costo.escrito === "total" ? costo.texto : total == null ? "" : fmt.pesos(total);

  function cambiar(campo, texto) {
    const limpio = campo === "unitario" ? fmt.clpDecimal(texto) : fmt.clp(texto);
    onCambiar(limpio ? { escrito: campo, texto: limpio } : COSTO_VACIO);
  }

  const placeholder = requerido ? "$" : "Opcional";
  return (
    <div className="fila">
      <Campo id={`${prefijo}-unitario`} etiqueta={`Costo por ${unidad}`} requerido={requerido} invalido={invalido}>
        <input className="entrada" id={`${prefijo}-unitario`} type="text" inputMode="decimal" autoComplete="off" placeholder={placeholder}
               value={unitarioTexto} onChange={(e) => cambiar("unitario", e.target.value)} />
      </Campo>
      <Campo id={`${prefijo}-total`} etiqueta="Costo total" requerido={requerido} invalido={invalido}>
        <input className="entrada" id={`${prefijo}-total`} type="text" inputMode="numeric" autoComplete="off" placeholder={placeholder}
               value={totalTexto} onChange={(e) => cambiar("total", e.target.value)} />
      </Campo>
    </div>
  );
}
