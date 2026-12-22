import { useState } from "react";
import { api } from "@/services/api";
import { useApp } from "@/context/AppContext";
import Dialogo from "@/components/Dialogo/Dialogo";
import ListaDestinatarios, { useDestinatarios } from "@/components/ListaDestinatarios/ListaDestinatarios";
import { useAvisos } from "@/context/AvisosContext";
import * as fmt from "@/utils/formato";

/* Los diálogos de VerCotizacion: eliminar, el bloqueo por falta de stock y
   el de aprobar (fechas + materiales a cargar a mano). */

export function DialogoEliminar({ abierto, cot, onCerrar, onConfirmar }) {
  return (
    <Dialogo abierto={abierto} onCerrar={onCerrar} onConfirmar={onConfirmar}>
      <h2 className="dlg__titulo">¿Eliminar la cotización?</h2>
      <p className="dlg__texto">
        La cotización {fmt.numero(cot.numero)} de {cot.empresa || "—"} se borra del listado. No se puede deshacer.
      </p>
      <div className="dlg__acciones">
        <button className="btn btn--fantasma btn--chico" onClick={onCerrar}>Cancelar</button>
        <button className="btn btn--peligro btn--chico" onClick={onConfirmar}>Eliminar</button>
      </div>
    </Dialogo>
  );
}

/* Bloqueo de verdad, sin forma de "aprobar igual" — a diferencia del aviso
   de nueva cotización (que deja guardar de todos modos), acá hay que
   resolver el faltante antes. "+ Nuevo rollo" lleva a Inventario con el
   textil ya elegido, y "Volver" desde ahí reaparece en esta cotización. */
export function DialogoMaterialesBloqueado({ abierto, faltantes, onCerrar, onNuevoRollo }) {
  return (
    <Dialogo abierto={abierto} onCerrar={onCerrar} className="dlg-materiales-bloqueado">
      <h2 className="dlg__titulo">
        <span className="aviso-materiales__icono" aria-hidden="true" style={{ marginRight: ".4em" }}>!</span>
        No se puede aprobar
      </h2>
      <p className="dlg__texto">Falta stock de estos textiles para cubrir la cotización:</p>
      <div className="materiales-faltantes">
        {faltantes.map((f) => (
          <div key={f.textil} className="material-falta">
            <div className="material-falta__info">
              <strong>{f.textil}</strong>
              <span>{textoFaltante(f)}</span>
            </div>
            <button className="btn btn--secundario btn--chico material-falta__btn" type="button"
                    onClick={() => onNuevoRollo(f.textil)}>+ Nuevo rollo</button>
          </div>
        ))}
      </div>
      <div className="dlg__acciones">
        <button className="btn btn--primario btn--chico" type="button" onClick={onCerrar}>Entendido</button>
      </div>
    </Dialogo>
  );
}

/* "Faltan X m" no se entiende cuando entre todos los rollos hay más de lo
   que se necesita: el problema es que ninguno alcanza para las piezas. */
export function textoFaltante(f) {
  const m = (n) => `${fmt.cantidad(n)} m`;
  return f.disponible >= f.necesario
    ? `Necesita ${m(f.necesario)}; hay ${m(f.disponible)}, pero ningún rollo alcanza para estas piezas`
    : `Faltan ${m(f.faltante)} — necesita ${m(f.necesario)}, hay ${m(f.disponible)}`;
}

/* Ningún rollo alcanza solo para un producto, pero repartiendo sus unidades
   entre varios sí (pedido de Bruno, 2026-12-22): se muestra cómo quedaría y
   se pregunta. Cada pieza sale entera de un rollo. */
export function DialogoDividirRollos({ abierto, division, onCerrar, onAceptar }) {
  return (
    <Dialogo abierto={abierto} onCerrar={onCerrar} onConfirmar={() => { onCerrar(); onAceptar(); }}
             className="dlg-dividir-rollos">
      <h2 className="dlg__titulo">¿Dividir entre varios rollos?</h2>
      <p className="dlg__texto">
        Ningún rollo alcanza solo. Si sigues, las unidades se reparten así, sin partir ninguna pieza:
      </p>
      <div className="dividir-rollos">
        {division.map((d) => (
          <div key={d.indice} className="dividir-rollos__producto">
            <div className="dividir-rollos__nombre">
              <strong>{d.indice + 1}. {d.producto || d.textil}</strong>
              <span>{[d.tema, `${fmt.plural(d.unidades, "unidad", "unidades")} de ${d.textil}`].filter(Boolean).join(" · ")}</span>
            </div>
            {d.partes.map((pt) => (
              <div key={pt.id} className="dividir-rollos__parte">
                <span>Rollo N° {pt.id}</span>
                <span className="dividir-rollos__num">
                  {fmt.plural(pt.unidades, "unidad", "unidades")} · {fmt.cantidad(pt.metros)} m
                </span>
              </div>
            ))}
          </div>
        ))}
      </div>
      <div className="dlg__acciones">
        <button className="btn btn--fantasma btn--chico" type="button" onClick={onCerrar}>Cancelar</button>
        <button className="btn btn--primario btn--chico" type="button" data-autofoco
                onClick={() => { onCerrar(); onAceptar(); }}>Dividir y seguir</button>
      </div>
    </Dialogo>
  );
}

/* Las dos fechas que pedía ui/dialogo_aprobar.py, con su misma regla:
   ingreso arranca en HOY (no en la fecha de la cotización) y se puede
   cambiar; entrega arranca vacía, se lleva el foco, y mientras no haya
   fecha el botón Aprobar queda apagado.

   Materiales "manual" (core.repositorio_materiales, tipo_consumo=="manual")
   asociados a los productos: se piden acá, porque recién ahora se sabe que
   la cotización se va a convertir en OP. Dejar un monto vacío es válido:
   ese material simplemente no se descuenta. */
export function DialogoAprobar({ abierto, cot, manuales, dividir, onCerrar, onEditar, onAprobada }) {
  return (
    <Dialogo abierto={abierto} onCerrar={onCerrar}>
      {/* Montado solo mientras está abierto: cada apertura arranca de cero. */}
      <FormularioAprobar cot={cot} manuales={manuales} dividir={dividir} onCerrar={onCerrar} onEditar={onEditar} onAprobada={onAprobada} />
    </Dialogo>
  );
}

function FormularioAprobar({ cot, manuales, dividir, onCerrar, onEditar, onAprobada }) {
  const { contexto } = useApp();
  const avisar = useAvisos();
  // A quién va el correo de la OP nueva (Bruno, 2026-11-11/13): se ve antes
  // de aprobar, y se puede sacar a alguien o sumar otro solo esta vez.
  const avisoOp = useDestinatarios("ops");
  // La fecha de hoy la pone Python (hoy_iso): la del sistema puede estar
  // corrida y tiene que ser la misma que usa el resto de la app.
  const [ingreso, setIngreso] = useState(contexto.hoy_iso || new Date().toISOString().slice(0, 10));
  const [entrega, setEntrega] = useState("");
  const [entregaInvalida, setEntregaInvalida] = useState(false);
  const [consumos, setConsumos] = useState({});
  const [faltantes, setFaltantes] = useState(null);
  const [enviando, setEnviando] = useState(false);
  const listo = !!(ingreso && entrega) && !enviando;

  async function aprobar() {
    if (!entrega) { setEntregaInvalida(true); return; }
    const consumosManuales = Object.fromEntries(
      Object.entries(consumos).map(([id, v]) => [id, fmt.aNumero(v)]).filter(([, v]) => v > 0),
    );
    setEnviando(true);
    const r = (await api.aprobar_cotizacion(cot.numero, ingreso, entrega, consumosManuales, avisoOp.para, !!dividir)) || {};
    setEnviando(false);
    if (r.ok) {
      // El correo va a la bandeja: cuando sale, la animación y su aviso
      // aparecen solos. Acá solo se avisa si no se pudo ni preparar.
      if (r.aviso && !r.aviso.ok) avisar(`La OP quedó aprobada, pero su correo no: ${r.aviso.error}`, "error", 10000);
      onCerrar(); onAprobada(); return;
    }
    // Stock insuficiente (red de seguridad: el stock cambió mientras el
    // diálogo estaba abierto) o la cotización ya no existe: NO se cierra, se
    // muestra qué falta, sin perder las fechas cargadas.
    setFaltantes(r.faltantes || []);
  }

  return (
    <form onSubmit={(e) => { e.preventDefault(); if (listo) aprobar(); }}>
      <h2 className="dlg__titulo">¿Aprobar la cotización {fmt.numero(cot.numero)}?</h2>
      <p className="dlg__texto">Aprobar una cotización la vuelve una OP: sale del listado y pasa al historial.</p>
      <div className="dlg__campos">
        <div className="campo">
          <label className="campo__etiqueta" htmlFor="fecha-ingreso" data-requerido>Fecha de ingreso</label>
          <input className="entrada" id="fecha-ingreso" type="date" value={ingreso}
                 onChange={(e) => setIngreso(e.target.value)} />
        </div>
        <div className="campo" data-invalido={entregaInvalida || undefined}>
          <label className="campo__etiqueta" htmlFor="fecha-entrega" data-requerido>Fecha de entrega</label>
          <input className="entrada" id="fecha-entrega" type="date" value={entrega} data-autofoco
                 onChange={(e) => { setEntrega(e.target.value); setEntregaInvalida(false); }} />
          <span className="campo__error">Poné una fecha de entrega.</span>
        </div>
      </div>

      {faltantes && (
        <div className="dlg-faltantes">
          <div className="dlg-faltantes__titulo">No se puede aprobar: faltan materiales</div>
          {faltantes.map((f) => (
            <p key={f.textil} className="dlg-faltantes__item">
              {f.textil} — {textoFaltante(f)}
            </p>
          ))}
        </div>
      )}

      <div className="dlg-aprobar__correo">
        <ListaDestinatarios titulo="Se le enviará un correo a" {...avisoOp} />
      </div>

      {manuales.length > 0 && (
        <div className="dlg-materiales-manuales">
          <div className="dlg-materiales-manuales__titulo">Materiales a cargar a mano</div>
          {manuales.map((m) => (
            <div key={m.id} className="campo">
              <label className="campo__etiqueta" htmlFor={`material-manual-${m.id}`}>{m.nombre}</label>
              <input className="entrada" type="number" min="0" step="any" placeholder="0"
                     id={`material-manual-${m.id}`} value={consumos[m.id] ?? ""}
                     onChange={(e) => setConsumos((c) => ({ ...c, [m.id]: e.target.value }))} />
            </div>
          ))}
        </div>
      )}

      <div className="dlg__acciones">
        <button type="button" className="btn btn--fantasma btn--chico" onClick={onCerrar}>Cancelar</button>
        <button type="button" className="btn btn--secundario btn--chico" onClick={() => { onCerrar(); onEditar(); }}>Editar</button>
        <button type="submit" className="btn btn--primario btn--chico" disabled={!listo}>Aprobar</button>
      </div>
    </form>
  );
}
