import { useCallback, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import { api } from "@/services/api";
import { useDatos } from "@/hooks/useDatos";
import { useAvisos } from "@/context/AvisosContext";
import { rutas } from "@/router/rutas";
import Pagina from "@/components/Pagina/Pagina";
import Cabecera from "@/components/Cabecera/Cabecera";
import Cargando from "@/components/Cargando/Cargando";
import Dialogo from "@/components/Dialogo/Dialogo";
import Etiqueta from "@/components/Etiqueta/Etiqueta";
import { Datos } from "@/components/Detalle/Detalle";
import Historial from "@/pages/Inventario/Historial";
import { BorrarMovimiento, EditarTinta, EliminarTinta, RegistrarCompra, RegistrarConsumo, UNIDADES } from "./DialogosTinta";
import * as fmt from "@/utils/formato";
import "@/pages/Inventario/Ficha.css";
import "./VerTinta.css";

/* La pantalla de una tinta (ver core/repositorio_tintas.py). Las tintas no se
   gastan solas al aprobar una OP: acá se registran a mano las compras y los
   consumos, con la fecha en que pasaron, para que el reporte mensual tenga
   los números del SII. Se valorizan a costo promedio ponderado. Cualquier
   movimiento se puede borrar (todo se recalcula desde los movimientos). */

const SIN_ENTRADAS = [];
const plata = (v, sufijo = "") => (v == null ? "—" : fmt.pesos(v) + sufijo);

async function cargarTinta(id) {
  const [tinta, proveedores] = await Promise.all([api.obtener_tinta(id), api.cargar_proveedores()]);
  return { tinta: tinta || null, proveedores: proveedores || [] };
}

export default function VerTinta() {
  const { id } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const aviso = useAvisos();
  const { datos, cargando, recargar } = useDatos(() => cargarTinta(id), [id]);
  const [dialogo, setDialogo] = useState(null);   // "compra" | "consumo" | "editar" | "eliminar" | null
  const [borrando, setBorrando] = useState(null); // el movimiento a borrar
  const t = datos?.tinta;
  const cerrar = () => setDialogo(null);
  const alGuardar = async (texto) => { cerrar(); await recargar(); aviso(texto, "info"); };

  async function eliminar() {
    cerrar();
    await api.eliminar_tinta(t.id);
    aviso("Tinta eliminada.", "info");
    if (location.state?.desde?.startsWith(rutas.inventario())) navigate(-1);
    else navigate(rutas.inventario({ vista: "tintas" }), { replace: true });
  }

  const pedirBorrar = useCallback((u) => setBorrando(u), []);
  const vista = useCallback((u) => vistaMovimiento(u, t), [t]);
  const titulo = t ? `Tinta · ${t.nombre || ""}` : "Tinta";

  return (
    <Pagina tema="inventario" titulo={titulo} className="pag-ficha-inventario pag-ver-tinta">
      <Cabecera titulo={titulo}>
        {t && (
          <>
            <button className="cab-btn" onClick={() => setDialogo("eliminar")}>Eliminar</button>
            <button className="cab-btn" onClick={() => setDialogo("editar")}>Editar</button>
            <button className="btn btn--primario btn--chico" onClick={() => setDialogo("consumo")}>Registrar consumo</button>
            <button className="btn btn--primario btn--chico" onClick={() => setDialogo("compra")}>Registrar compra</button>
          </>
        )}
      </Cabecera>

      <main className="contenido">
        {cargando ? <Cargando /> : !t ? (
          <p className="seccion-titulo">No se pudo cargar la tinta.</p>
        ) : (
          <div className="ficha">
            <Hoja t={t} />
            <Historial entradas={t.movimientos || SIN_ENTRADAS} vista={vista} onDeshacer={pedirBorrar} deshacerTodas
                       vacio="Todavía no hay compras ni consumos registrados para esta tinta." />
          </div>
        )}
      </main>

      {t && (
        <>
          <datalist id="lista-proveedores">{datos.proveedores.map((p) => <option key={p} value={p} />)}</datalist>
          <Dialogo abierto={dialogo === "compra"} onCerrar={cerrar} className="dlg-tinta">
            <RegistrarCompra t={t} onCerrar={cerrar} onGuardado={alGuardar} />
          </Dialogo>
          <Dialogo abierto={dialogo === "consumo"} onCerrar={cerrar} className="dlg-tinta">
            <RegistrarConsumo t={t} onCerrar={cerrar} onGuardado={alGuardar} />
          </Dialogo>
          <Dialogo abierto={dialogo === "editar"} onCerrar={cerrar} className="dlg-tinta">
            <EditarTinta t={t} onCerrar={cerrar} onGuardado={alGuardar} />
          </Dialogo>
          <Dialogo abierto={dialogo === "eliminar"} onCerrar={cerrar} className="dlg--desenfoque">
            <EliminarTinta t={t} onCerrar={cerrar} onEliminar={eliminar} />
          </Dialogo>
          <Dialogo abierto={!!borrando} onCerrar={() => setBorrando(null)} className="dlg--desenfoque">
            <BorrarMovimiento key={borrando?.id} t={t} mov={borrando} onCerrar={() => setBorrando(null)}
                              onBorrado={async () => { setBorrando(null); await recargar(); aviso("Movimiento borrado.", "info"); }} />
          </Dialogo>
        </>
      )}
    </Pagina>
  );
}

function Hoja({ t }) {
  const u = t.simbolo;
  const mono = { mono: true };
  const unidad = UNIDADES.find((x) => x.valor === t.unidad)?.etiqueta || "Litros";
  return (
    <section className="hoja">
      <div className="hoja__cab">
        <div className="hoja__cab-izq">
          <span className="hoja__nombre--principal">{t.nombre || "—"}</span>
        </div>
        <Etiqueta>{unidad}</Etiqueta>
      </div>
      <Datos lista={[
        ["Cantidad", `${fmt.cantidad(t.cantidad)} ${u}`, mono],
        ["Costo promedio", plata(t.costo_unitario, `/${u}`), mono],
        ["Valor del stock", plata(t.valor), mono],
        ["Comprado este mes", `${fmt.cantidad(t.comprado_mes)} ${u}`, mono],
        ["Usado este mes", `${fmt.cantidad(t.usado_mes)} ${u}`, mono],
        ["Proveedor", t.proveedor || "—"],
      ]} />
    </section>
  );
}

function vistaMovimiento(u, t) {
  const s = t.simbolo;
  const compra = u.tipo === "compra";
  return {
    chip: compra ? "Compra" : "Consumo",
    variante: compra ? "restock" : "consumo",
    neto: `${compra ? "+" : "-"}${fmt.cantidad(u.cantidad)} ${s}`,
    cambio: `${fmt.cantidad(u.cantidad_anterior)} → ${fmt.cantidad(u.cantidad_nueva)} ${s}`,
    fecha: u.fecha,
    descripcion: u.descripcion || null,
    datos: compra ? [
      ["Proveedor", u.proveedor],
      ["Costo total", plata(u.valor)],
      ["Costo unitario", plata(u.costo_unitario, `/${s}`)],
    ] : [
      ["Valor a costo", plata(u.valor)],
      ["Costo promedio", plata(u.costo_unitario, `/${s}`)],
    ],
  };
}
