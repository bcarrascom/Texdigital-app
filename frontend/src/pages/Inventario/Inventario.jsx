import { useCallback, useEffect, useRef, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router";
import { AnimatePresence, motion } from "motion/react";
import { api } from "@/services/api";
import { rutas } from "@/router/rutas";
import { useAvisos } from "@/context/AvisosContext";
import SwitchIconos from "@/components/SwitchIconos/SwitchIconos";
import IconoTextiles from "@/assets/svg/spiral.svg?react";
import IconoMateriales from "@/assets/svg/boxes.svg?react";
import IconoTintas from "@/assets/svg/droplet.svg?react";
import { DialogoTextil } from "@/pages/Configuracion/DialogosCatalogo";
import { DialogoTintaNueva } from "@/pages/VerTinta/DialogosTinta";
import TablaRollos from "./TablaRollos";
import TablaMateriales from "./TablaMateriales";
import TablaTintas from "./TablaTintas";
import { DialogoMaterial, DialogoRollo } from "./DialogosInventario";
import { entrarAlModulo, seguirClave } from "./memoria";
import "./Inventario.css";

/* Contenido del módulo Inventario (antes, su panel en menu.html): dos tablas
   —rollos de tela y materiales no textiles— con un switch al lado del título
   para pasar de una a otra, y la lista de proveedores. Cada fila lleva a la
   pantalla de ese rollo/material, donde están sus ajustes; acá solo se da de
   alta (el "+" de cada tabla) y se activa/desactiva un rollo de un toque.
   "Proveedores" es un atajo a esa categoría de Configuración, donde vive la
   lista.

   La URL manda (para que "Volver" desde un rollo/material reaparezca en la
   misma tabla):
     ?vista=materiales      la tabla de materiales en vez de la de rollos
     ?vista=tintas          la de tintas (2026-12-01, ver pages/VerTinta)
     ?buscar=<textil>       la búsqueda de rollos ya escrita (aviso de stock)
     ?nuevo_textil=<textil> abre "Rollo nuevo" con ese textil ya elegido (los
                            atajos "+ Nuevo rollo" de los avisos de materiales) */

const VISTAS = [
  { valor: "textiles", Icono: IconoTextiles, titulo: "Rollos de tela" },
  { valor: "materiales", Icono: IconoMateriales, titulo: "Materiales" },
  { valor: "tintas", Icono: IconoTintas, titulo: "Tintas" },
];
const BAJADAS = {
  textiles: "Rollos de tela — stock disponible.",
  materiales: "Materiales — stock disponible.",
  tintas: "Tintas — stock disponible.",
};
const FUNDIDO = { duration: 0.18 };   // --m-rapida, como el resto de los repintados de contenido
// Sin datos todavía: listas vacías estables (un [] nuevo por render rompería el memo de las tablas).
const VACIO = { rollos: [], materiales: [], tintas: [], textiles: [], proveedores: [], nombres: [] };

/* Todo lo que necesitan las tres tablas y sus formularios, de una vez. */
export async function cargarInventario() {
  const [rollos, materiales, tintas, textiles, proveedores, nombres] = await Promise.all([
    api.listar_rollos(), api.listar_materiales(), api.listar_tintas(), api.cargar_textiles_inventario(),
    api.cargar_proveedores(), api.cargar_nombres_materiales(),
  ]);
  return { rollos: rollos || [], materiales: materiales || [], tintas: tintas || [], textiles: textiles || [],
           proveedores: proveedores || [], nombres: nombres || [] };
}

export default function Inventario({ datos, recargar }) {
  const navigate = useNavigate();
  const aviso = useAvisos();
  const { pathname, search, key } = useLocation();
  const [params, setParams] = useSearchParams();
  const vista = ["materiales", "tintas"].includes(params.get("vista")) ? params.get("vista") : "textiles";
  const d = datos || VACIO;

  // El scroll y lo elegido en cada tabla, si se vuelve de un rollo o material
  // (ver memoria.js). Antes de que se dibujen las tablas, que lo leen.
  useState(() => entrarAlModulo(key));
  useEffect(() => seguirClave(key), [key]);

  const masRollo = useRef(null);
  const masMaterial = useRef(null);
  const masTinta = useRef(null);
  const [dialogo, setDialogo] = useState(null);   // "rollo" | "material" | "tinta" | null
  const [textilInicial, setTextilInicial] = useState("");
  /* "Textil nuevo" del rollo: el diálogo de Configuración por encima del de
     "Rollo nuevo" (acá y no dentro de él: un Escape o un Enter adentro
     llegarían también al de abajo). */
  const [textilNuevo, setTextilNuevo] = useState(null);     // { nombre } con el diálogo abierto
  const [textilCreado, setTextilCreado] = useState(null);   // { nombre, ancho } recién agregado

  /* Llegando con ?nuevo_textil: se abre "Rollo nuevo" con el textil elegido y
     el parámetro se saca (si no, volver a esta pantalla lo reabriría). */
  const nuevoTextil = params.get("nuevo_textil");
  useEffect(() => {
    if (!nuevoTextil) return;
    setTextilInicial(nuevoTextil);
    setTextilCreado(null);
    setParams((p) => { const n = new URLSearchParams(p); n.delete("nuevo_textil"); return n; }, { replace: true });
    // Después del primer cuadro: el botón "+" de donde nace el diálogo tiene que estar en su lugar.
    requestAnimationFrame(() => setDialogo("rollo"));
  }, [nuevoTextil]);

  const cambiarVista = (v) => setParams((p) => {
    const n = new URLSearchParams(p);
    if (v === "textiles") n.delete("vista"); else n.set("vista", v);
    return n;
  }, { replace: true });

  const desde = pathname + search;
  const cerrar = () => setDialogo(null);
  const alGuardar = async () => { cerrar(); await recargar(); };

  /* Las tablas están memorizadas (memo): abrir o cerrar un diálogo cambia el
     estado de esta página, y sin esto se volvía a dibujar cada fila — con
     cientos de rollos, la animación del diálogo se congelaba. Por eso todo lo
     que se les pasa tiene que ser estable entre renders: `recargar` cambia
     en cada render del módulo, así que se lee desde un ref. */
  const recargarRef = useRef(recargar);
  useEffect(() => { recargarRef.current = recargar; });
  const abrirRollo = useCallback((id) => navigate(rutas.verRollo(id), { state: { desde } }), [navigate, desde]);
  const abrirMaterial = useCallback((id) => navigate(rutas.verMaterial(id), { state: { desde } }), [navigate, desde]);
  const nuevoRollo = useCallback(() => { setTextilInicial(""); setTextilCreado(null); setDialogo("rollo"); }, []);
  const nuevoMaterial = useCallback(() => setDialogo("material"), []);
  const abrirTinta = useCallback((id) => navigate(rutas.verTinta(id), { state: { desde } }), [navigate, desde]);
  const nuevaTinta = useCallback(() => setDialogo("tinta"), []);
  const cambiarEstado = useCallback(async (id, activo) => {
    await api.cambiar_estado_rollo(id, activo);
    await recargarRef.current();
  }, []);

  return (
    <>
      <div>
        <div className="modulo-cuerpo__titulo-fila">
          <h1 className="modulo-cuerpo__titulo">Inventario</h1>
          <SwitchIconos opciones={VISTAS} valor={vista} onCambiar={cambiarVista} etiqueta="Vista de inventario" />
          <span className="cabecera__sep" />
          <button className="cab-btn" type="button" title="Cuánto se usó y cuánto queda, mes a mes"
                  onClick={() => navigate(rutas.reportesInventario(), { state: { desde } })}>Reportes</button>
          <button className="cab-btn" type="button" title="Abrir la lista de proveedores, en Configuración"
                  onClick={() => navigate(rutas.configuracion("proveedores"), { state: { desde } })}>Proveedores</button>
        </div>
        <p className="modulo-cuerpo__bajada">
          {BAJADAS[vista]}
        </p>
      </div>

      <section className="modulo-seccion">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div key={vista} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={FUNDIDO}>
            {vista === "textiles" ? (
              <TablaRollos
                rollos={d.rollos} buscarInicial={params.get("buscar") || ""}
                botonNuevo={masRollo} onNuevo={nuevoRollo} onAbrir={abrirRollo} onCambiarEstado={cambiarEstado}
              />
            ) : vista === "materiales" ? (
              <TablaMateriales
                materiales={d.materiales} botonNuevo={masMaterial} onNuevo={nuevoMaterial} onAbrir={abrirMaterial}
              />
            ) : (
              <TablaTintas tintas={d.tintas} botonNuevo={masTinta} onNuevo={nuevaTinta} onAbrir={abrirTinta} />
            )}
          </motion.div>
        </AnimatePresence>
      </section>

      <datalist id="lista-proveedores">
        {d.proveedores.map((p) => <option key={p} value={p} />)}
      </datalist>
      <DialogoRollo abierto={dialogo === "rollo"} origen={masRollo} textiles={d.textiles} textilInicial={textilInicial}
                    textilCreado={textilCreado} onTextilNuevo={(nombre) => setTextilNuevo({ nombre })}
                    onCerrar={cerrar} onGuardado={alGuardar} />
      <DialogoTextil abierto={!!textilNuevo} nombreInicial={textilNuevo?.nombre} onCerrar={() => setTextilNuevo(null)}
                     onHecho={async (_r, textil) => {
                       setTextilNuevo(null);
                       await recargar();   // la lista de textiles del campo
                       setTextilCreado(textil);
                       aviso(`«${textil.nombre}» agregado a Configuración › Textiles.`, "info");
                     }} />
      <DialogoMaterial abierto={dialogo === "material"} origen={masMaterial} materiales={d.materiales} nombres={d.nombres}
                       onCerrar={cerrar} onGuardado={alGuardar} />
      {/* Guardada, se abre: ahí se registran sus compras y consumos. */}
      <DialogoTintaNueva abierto={dialogo === "tinta"} origen={masTinta} onCerrar={cerrar}
                         onGuardado={(t) => { cerrar(); aviso("Tinta agregada.", "info"); abrirTinta(t.id); }} />
    </>
  );
}
