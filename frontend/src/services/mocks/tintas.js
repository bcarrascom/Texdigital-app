/* Mocks de las tintas de Inventario (ui/api_inventario.py, sección Tintas).
   En memoria, con la misma cuenta que core/repositorio_tintas.py::recorrer:
   costo promedio ponderado, recorriendo los movimientos por fecha. */

const SIMBOLO = { litro: "L", kilo: "kg", unidad: "un." };
let siguiente = 1;
const nuevoId = () => `t${siguiente++}`;
const dmaDe = (fecha) => (/^\d{4}-/.test(fecha || "") ? fecha.split("-").reverse().join("/") : fecha)
  || new Date().toLocaleDateString("es-CL", { day: "2-digit", month: "2-digit", year: "numeric" }).replace(/-/g, "/");
const clave = (dma) => dma.split("/").reverse().join("-");

function recorrer(movs) {
  let cantidad = 0, costo = null, negativo = null;
  const salida = movs.slice().sort((a, b) => clave(a.fecha).localeCompare(clave(b.fecha)) || a.n - b.n).map((m) => {
    const anterior = cantidad, e = { ...m };
    if (m.tipo === "compra") {
      const base = costo != null ? Math.max(cantidad, 0) : 0;
      cantidad += m.cantidad;
      costo = ((costo || 0) * base + m.costo_total) / (base + m.cantidad);
      e.costo_unitario = m.costo_total / m.cantidad;
      e.valor = m.costo_total;
    } else {
      cantidad -= m.cantidad;
      e.costo_unitario = costo;
      e.valor = m.cantidad * (costo || 0);
    }
    if (cantidad < -1e-9 && !negativo) negativo = m.fecha;
    return { ...e, cantidad_anterior: anterior, cantidad_nueva: cantidad, costo_promedio: costo };
  });
  return { salida, cantidad, costo, negativo };
}

function conEstado(t) {
  const { salida, cantidad, costo } = recorrer(t.movimientos);
  const mes = clave(dmaDe("")).slice(0, 7);
  const delMes = salida.filter((m) => clave(m.fecha).startsWith(mes));
  return {
    ...t, movimientos: salida, simbolo: SIMBOLO[t.unidad], cantidad, costo_unitario: costo,
    valor: costo == null ? null : cantidad * costo,
    comprado_mes: delMes.filter((m) => m.tipo === "compra").reduce((s, m) => s + m.cantidad, 0),
    usado_mes: delMes.filter((m) => m.tipo === "consumo").reduce((s, m) => s + m.cantidad, 0),
  };
}

const mov = (tipo, fecha, cantidad, extra = {}) => ({ id: nuevoId(), n: siguiente, tipo, fecha, cantidad, descripcion: "", ...extra });

const tintas = [
  { id: "cian", nombre: "Tinta cian", unidad: "litro", proveedor: "Sublitex", movimientos: [
    mov("compra", "02/10/2026", 10, { costo_total: 120000, proveedor: "Sublitex", descripcion: "Stock inicial" }),
    mov("consumo", "31/10/2026", 4, { descripcion: "Consumo de octubre" }),
    mov("compra", "05/11/2026", 5, { costo_total: 70000, proveedor: "Sublitex" }),
  ] },
  { id: "negro", nombre: "Tinta negra", unidad: "litro", proveedor: "", movimientos: [
    mov("compra", "02/10/2026", 8, { costo_total: 88000 }),
  ] },
];

function guardarSiNoQuedaNegativa(t, movimientos) {
  const { negativo } = recorrer(movimientos);
  if (negativo) return { error: `Así la tinta quedaría en negativo el ${negativo}: se estaría gastando más de lo que se había comprado hasta ese día.` };
  t.movimientos = movimientos;
  return conEstado(t);
}

const buscar = (id) => tintas.find((t) => t.id === id);

export default {
  listar_tintas: () => tintas.slice().sort((a, b) => a.nombre.localeCompare(b.nombre, "es")).map(conEstado),
  obtener_tinta: (id) => (buscar(id) ? conEstado(buscar(id)) : null),
  crear_tinta: (nombre, unidad = "litro", proveedor = "", cantidad = null, costo_total = null, fecha = null) => {
    if (tintas.some((t) => t.nombre.toLowerCase() === nombre.trim().toLowerCase())) return { error: `Ya hay una tinta que se llama «${nombre}».` };
    const t = { id: nuevoId(), nombre: nombre.trim(), unidad, proveedor, movimientos: [] };
    if (cantidad) t.movimientos.push(mov("compra", dmaDe(fecha), cantidad, { costo_total, proveedor, descripcion: "Stock inicial" }));
    tintas.push(t);
    return conEstado(t);
  },
  editar_tinta: (id, nombre, unidad, proveedor = "") => {
    const t = buscar(id);
    if (!t) return null;
    Object.assign(t, { nombre, unidad, proveedor });
    return conEstado(t);
  },
  registrar_compra_tinta: (id, cantidad, costo_total, fecha, proveedor = "", descripcion = "") => {
    const t = buscar(id);
    if (!t) return null;
    if (proveedor) t.proveedor = proveedor;
    return guardarSiNoQuedaNegativa(t, [...t.movimientos, mov("compra", dmaDe(fecha), cantidad, { costo_total, proveedor, descripcion })]);
  },
  registrar_consumo_tinta: (id, cantidad, fecha, descripcion = "") => {
    const t = buscar(id);
    if (!t) return null;
    return guardarSiNoQuedaNegativa(t, [...t.movimientos, mov("consumo", dmaDe(fecha), cantidad, { descripcion })]);
  },
  eliminar_movimiento_tinta: (id, idMov) => {
    const t = buscar(id);
    if (!t) return null;
    return guardarSiNoQuedaNegativa(t, t.movimientos.filter((m) => m.id !== idMov));
  },
  eliminar_tinta: (id) => {
    const i = tintas.findIndex((t) => t.id === id);
    if (i < 0) return false;
    tintas.splice(i, 1);
    return true;
  },
};
