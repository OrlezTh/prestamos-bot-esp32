"""Bot de Telegram para recordar cobros de préstamos. Corre con: python bot.py"""
import logging
import os
import re
from datetime import date, time as dtime, timedelta
from functools import wraps

from dotenv import load_dotenv
from telegram import InlineKeyboardButton as Btn, InlineKeyboardMarkup as Markup, Update
from telegram.error import BadRequest
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters,
)

load_dotenv()

import db  # noqa: E402
from db import plata  # noqa: E402

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("apscheduler.executors").setLevel(logging.WARNING)

TOKEN = os.environ["TELEGRAM_TOKEN"]
CHAT_ID = int(os.environ.get("TELEGRAM_CHAT_ID") or 0)  # 0 = todavía no configurado
DUENO = os.environ.get("BOT_DUENO", "thiago")
HORA = os.environ.get("HORA_RECORDATORIO", "09:00")

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
         "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]

AYUDA = (
    "Comandos:\n"
    "/mes – lo que hay por cobrar hasta fin de este mes (/mes 12 para otro mes)\n"
    "/lista – todos los deudores\n"
    "/nuevo – cargar un préstamo\n"
    "/cancelar – cortar lo que estés haciendo\n"
    "/id – ver tu chat ID\n\n"
    "Cada día a las " + HORA + " te aviso lo que vence hoy, mañana o está atrasado."
)

PASOS_NUEVO = [
    ("nombre", "Nombre del deudor:"),
    ("apellido", "Apellido:"),
    ("prestado", "Monto prestado ($):"),
    ("cantidad_cuotas", "Cantidad de cuotas:"),
    ("cuota_monto", "Monto por cuota ($):"),
    ("primer_vencimiento", "Fecha de la primera cuota (dd/mm/aaaa, o . para hoy):"),
]


# ---------- Helpers ----------

def nombre_mes(m) -> str:
    return MESES[m - 1]


def numero(texto: str):
    solo = re.sub(r"\D", "", texto)
    return int(solo) if solo else None


def parse_fecha(texto: str):
    """'.' = hoy; 'dd/mm' (año actual) o 'dd/mm/aaaa'. Devuelve date o None."""
    t = texto.strip()
    if t == ".":
        return db.hoy()
    m = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?", t)
    if not m:
        return None
    anio = int(m[3]) if m[3] else db.hoy().year
    if anio < 100:
        anio += 2000
    try:
        return date(anio, int(m[2]), int(m[1]))
    except ValueError:
        return None


def fecha_txt(iso: str, anio: bool = True) -> str:
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}" if anio else f"{d}/{m}"


def quien(p) -> str:
    return f"{p['Nombre']} {p['Apellido']}".title()


def etiqueta(p, c) -> str:
    s = f"{quien(p)} — cuota {c['Cuota']}/{p['Cantidad_cuotas']}\n"
    if c["Pagado"]:
        s += f"✅ Pagada · {plata(c['Total'])}"
    else:
        s += f"💲 {plata(c['Saldo'])} pendiente"
        if c["Cobrado"]:
            s += f" (de {plata(c['Total'])}, ya pagó {plata(c['Cobrado'])})"
        s += f" · vence {fecha_txt(c['Vencimiento'])}"
    if c["Atrasada"]:
        s += " ⚠️ atrasada"
    if c["Comentario"]:
        s += f"\n💬 {c['Comentario']}"
    return s


def solo_yo(fn):
    """Ignora a cualquiera que no sea el chat configurado y atrapa errores."""
    @wraps(fn)
    async def envoltorio(update: Update, context: ContextTypes.DEFAULT_TYPE):
        chat = update.effective_chat
        if not CHAT_ID or chat is None or chat.id != CHAT_ID:
            return
        try:
            return await fn(update, context)
        except db.ErrorDatos as e:
            await chat.send_message(f"⚠️ {e.detalle}")
        except Exception:
            logging.exception("Error en %s", fn.__name__)
            await chat.send_message("⚠️ Algo falló, probá de nuevo.")
    return envoltorio


async def mostrar(update: Update, texto: str, teclado=None):
    """Edita el mensaje del botón apretado; si no hay, manda uno nuevo."""
    q = update.callback_query
    if q:
        try:
            await q.edit_message_text(texto, reply_markup=teclado)
            return
        except BadRequest as e:
            if "not modified" in str(e).lower():
                return
    await update.effective_chat.send_message(texto, reply_markup=teclado)


def teclado_aviso(pid, idx):
    return Markup([
        [Btn("✅ Cobrado", callback_data=f"cobrar:{pid}:{idx}"),
         Btn("💰 Parcial", callback_data=f"par:{pid}:{idx}")],
        [Btn("❌ No cobrado", callback_data=f"no:{pid}:{idx}"),
         Btn("⚙️ Más", callback_data=f"c:{pid}:{idx}")],
    ])


def boton_mas(pid, idx):
    return Markup([[Btn("⚙️ Más", callback_data=f"c:{pid}:{idx}")]])


# ---------- Avisos ----------

async def enviar_pendientes(bot, hasta: date, titulo: str, callar_si_vacio: bool = False):
    items = db.pendientes(hasta, DUENO)
    if not items:
        if not callar_si_vacio:
            await bot.send_message(CHAT_ID, f"🎉 No hay cuotas por cobrar {titulo}.")
        return
    hoy = db.hoy()
    total = sum(c["Saldo"] for _, _, c in items)
    atrasadas = sum(1 for _, _, c in items if c["Atrasada"])
    cab = f"📅 {len(items)} cuota(s) por cobrar {titulo} · {plata(total)}"
    if atrasadas:
        cab += f"\n⚠️ {atrasadas} atrasada(s)"
    await bot.send_message(CHAT_ID, cab)
    for p, idx, c in items:
        venc = date.fromisoformat(c["Vencimiento"])
        marca = "🔔 HOY\n" if venc == hoy else "⏰ MAÑANA\n" if venc == hoy + timedelta(days=1) else ""
        await bot.send_message(CHAT_ID, marca + etiqueta(p, c), reply_markup=teclado_aviso(p["id"], idx))


async def recordatorio(context: ContextTypes.DEFAULT_TYPE):
    if CHAT_ID:
        await enviar_pendientes(
            context.bot, db.hoy() + timedelta(days=1),
            "(vence hoy, mañana o está atrasado)", callar_si_vacio=True)


async def latido(context: ContextTypes.DEFAULT_TYPE):
    try:
        db.registrar_latido("bot")
    except Exception:
        logging.exception("No se pudo registrar el latido")


# ---------- Vistas ----------

def icono(c) -> str:
    if c["Pagado"]:
        return "✅"
    if c["Atrasada"]:
        return "⚠️"
    return "🟡" if c["Estado"] == "parcial" else "⏳"


async def mostrar_lista(update: Update):
    prestamos = db.listar(DUENO)
    if not prestamos:
        await mostrar(update, "No hay préstamos cargados. Usá /nuevo.")
        return
    filas = []
    for p in prestamos:
        pagas = sum(1 for c in p["Cuotas"] if c["Pagado"])
        filas.append([Btn(f"{quien(p)} · {pagas}/{p['Cantidad_cuotas']} · falta {plata(p['Falta'])}",
                          callback_data=f"p:{p['id']}")])
    await mostrar(update, "👥 Deudores:", Markup(filas))


async def mostrar_deudor(update: Update, pid: str):
    p = db.obtener(pid)
    texto = (f"👤 {quien(p)}\n"
             f"Prestado: {plata(p['Prestado'])} · Total a cobrar: {plata(p['Monto_total'])}\n"
             f"Cobrado: {plata(p['Cobrado'])} · Falta: {plata(p['Falta'])}")
    filas = []
    for i, c in enumerate(p["Cuotas"]):
        monto = c["Total"] if c["Pagado"] else c["Saldo"]
        filas.append([Btn(
            f"{c['Cuota']} · {fecha_txt(c['Vencimiento'], False)} · {plata(monto)} {icono(c)}",
            callback_data=f"c:{pid}:{i}")])
    filas.append([Btn("➕ Agregar cuota", callback_data=f"addc:{pid}"),
                  Btn("🗑 Borrar deudor", callback_data=f"delp:{pid}")])
    filas.append([Btn("⬅ Lista", callback_data="lista")])
    await mostrar(update, texto, Markup(filas))


async def menu_cuota(update: Update, pid: str, idx: int):
    p = db.obtener(pid)
    if not 0 <= idx < len(p["Cuotas"]):
        raise db.ErrorDatos(404, "Cuota no encontrada")
    c = p["Cuotas"][idx]
    estado = {"pagada": "✅ Pagada", "parcial": "🟡 Pago parcial", "pendiente": "⏳ Pendiente"}[c["Estado"]]
    texto = f"{estado}\n{etiqueta(p, c)}"
    if c["Pagos"]:
        texto += "\n\nPagos:\n" + "\n".join(
            f"• {plata(x['Monto'])} el {fecha_txt(x['Fecha'], False)}"
            + (f" — {x['Comentario']}" if x["Comentario"] else "")
            for x in c["Pagos"])
    filas = []
    if c["Saldo"] > 0:
        filas.append([Btn("✅ Cobrar saldo", callback_data=f"cobrar:{pid}:{idx}"),
                      Btn("💰 Pago parcial", callback_data=f"par:{pid}:{idx}")])
    filas.append([Btn("💬 Comentar", callback_data=f"com:{pid}:{idx}"),
                  Btn("💲 Monto", callback_data=f"monto:{pid}:{idx}")])
    filas.append([Btn("📅 Vencimiento", callback_data=f"venc:{pid}:{idx}"),
                  Btn("🗑 Borrar cuota", callback_data=f"del:{pid}:{idx}")])
    for k, x in enumerate(c["Pagos"]):
        filas.append([Btn(f"↩️ Deshacer {plata(x['Monto'])} ({fecha_txt(x['Fecha'], False)})",
                          callback_data=f"undo:{pid}:{idx}:{k}")])
    filas.append([Btn("⬅ Volver", callback_data=f"p:{pid}")])
    await mostrar(update, texto, Markup(filas))


async def pedir(update: Update, context: ContextTypes.DEFAULT_TYPE, estado: dict, pregunta: str):
    context.user_data["esperando"] = estado
    await update.effective_chat.send_message(pregunta + "\n(/cancelar para salir)")


# ---------- Comandos ----------

async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_chat.send_message(f"Tu chat ID es: {update.effective_chat.id}")


@solo_yo
async def cmd_ayuda(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_chat.send_message(AYUDA)


@solo_yo
async def cmd_mes(update: Update, context: ContextTypes.DEFAULT_TYPE):
    hoy = db.hoy()
    mes, anio = hoy.month, hoy.year
    if context.args:
        n = numero(context.args[0])
        if n is None or not 1 <= n <= 12:
            await update.effective_chat.send_message("El mes tiene que ser de 1 a 12.")
            return
        mes = n
        if mes < hoy.month:
            anio += 1  # un mes anterior al actual se entiende como el del año que viene
    hasta = date(anio, mes, db.ultimo_dia(anio, mes))
    await enviar_pendientes(context.bot, hasta, f"hasta fin de {nombre_mes(mes)}")


@solo_yo
async def cmd_lista(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await mostrar_lista(update)


@solo_yo
async def cmd_nuevo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await pedir(update, context, {"tipo": "nuevo", "paso": 0, "datos": {}}, PASOS_NUEVO[0][1])


@solo_yo
async def cmd_cancelar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("esperando", None)
    await update.effective_chat.send_message("Cancelado.")


# ---------- Botones ----------

@solo_yo
async def botones(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    a = q.data.split(":")
    cmd = a[0]

    if cmd == "lista":
        await mostrar_lista(update)
    elif cmd == "p":
        await mostrar_deudor(update, a[1])
    elif cmd == "c":
        await menu_cuota(update, a[1], int(a[2]))
    elif cmd == "cobrar":
        pid, idx = a[1], int(a[2])
        db.pagar(pid, idx)
        p = db.obtener(pid)
        await mostrar(update, f"✅ Cobrado\n{etiqueta(p, p['Cuotas'][idx])}", boton_mas(pid, idx))
    elif cmd == "par":
        pid, idx = a[1], int(a[2])
        c = db.obtener(pid)["Cuotas"][idx]
        await pedir(update, context, {"tipo": "parcial", "pid": pid, "idx": idx},
                    f"¿Cuánto te pagó? (saldo: {plata(c['Saldo'])})")
    elif cmd == "no":
        pid, idx = a[1], int(a[2])
        p = db.obtener(pid)
        await mostrar(update, f"❌ No cobrado\n{etiqueta(p, p['Cuotas'][idx])}", boton_mas(pid, idx))
        await pedir(update, context, {"tipo": "comentario", "pid": pid, "idx": idx},
                    "¿Querés dejar un comentario? Escribilo ahora.")
    elif cmd == "com":
        await pedir(update, context, {"tipo": "comentario", "pid": a[1], "idx": int(a[2])},
                    "Escribí el comentario (mandá - para borrarlo).")
    elif cmd == "monto":
        await pedir(update, context, {"tipo": "monto", "pid": a[1], "idx": int(a[2])},
                    "¿Cuál es el nuevo monto de la cuota?")
    elif cmd == "venc":
        await pedir(update, context, {"tipo": "venc", "pid": a[1], "idx": int(a[2])},
                    "¿Nueva fecha de vencimiento? (dd/mm/aaaa, o dd/mm para este año)")
    elif cmd == "undo":
        pid, idx, k = a[1], int(a[2]), int(a[3])
        pagos = db.obtener(pid)["Cuotas"][idx]["Pagos"]
        if not 0 <= k < len(pagos):
            raise db.ErrorDatos(404, "Pago no encontrado")
        db.deshacer_pago(pid, idx, pagos[k]["id"])
        await menu_cuota(update, pid, idx)
    elif cmd == "del":
        await mostrar(update, "¿Borrar esta cuota y sus pagos?", Markup([[
            Btn("Sí, borrar", callback_data=f"delok:{a[1]}:{a[2]}"),
            Btn("Cancelar", callback_data=f"c:{a[1]}:{a[2]}")]]))
    elif cmd == "delok":
        db.borrar_cuota(a[1], int(a[2]))
        await mostrar_deudor(update, a[1])
    elif cmd == "addc":
        await pedir(update, context, {"tipo": "addcuota", "pid": a[1]},
                    "¿Monto de la nueva cuota? (mandá . para usar el monto habitual)")
    elif cmd == "delp":
        await mostrar(update, "¿Borrar al deudor con todas sus cuotas y pagos? No se puede deshacer.", Markup([[
            Btn("Sí, borrar", callback_data=f"delpok:{a[1]}"),
            Btn("Cancelar", callback_data=f"p:{a[1]}")]]))
    elif cmd == "delpok":
        db.borrar(a[1])
        await mostrar_lista(update)


# ---------- Texto libre (respuestas a preguntas del bot) ----------

@solo_yo
async def texto(update: Update, context: ContextTypes.DEFAULT_TYPE):
    est = context.user_data.get("esperando")
    chat = update.effective_chat
    if not est:
        await chat.send_message("No te entendí. Usá /ayuda para ver los comandos.")
        return
    t = update.message.text.strip()
    tipo = est["tipo"]

    if tipo == "nuevo":
        clave = PASOS_NUEVO[est["paso"]][0]
        if clave in ("nombre", "apellido"):
            valor = t
        elif clave == "primer_vencimiento":
            valor = parse_fecha(t)
        else:
            valor = numero(t)
        if valor is None or valor == "":
            await chat.send_message("No te entendí, probá de nuevo.")
            return
        est["datos"][clave] = valor
        est["paso"] += 1
        if est["paso"] < len(PASOS_NUEVO):
            await chat.send_message(PASOS_NUEVO[est["paso"]][1])
            return
        d = est["datos"]
        context.user_data.pop("esperando", None)  # si crear() rechaza algo, se arranca de nuevo
        nuevo = db.crear(d["nombre"], d["apellido"], d["prestado"], d["cantidad_cuotas"],
                         d["cuota_monto"], d["primer_vencimiento"], DUENO)
        await chat.send_message("✅ Préstamo creado.")
        await mostrar_deudor(update, nuevo["id"])
        return

    pid = est["pid"]
    if tipo == "comentario":
        db.comentar(pid, est["idx"], "" if t == "-" else t)
        context.user_data.pop("esperando", None)
        await chat.send_message("💬 Comentario guardado." if t != "-" else "💬 Comentario borrado.")
        await menu_cuota(update, pid, est["idx"])
    elif tipo == "parcial":
        n = numero(t)
        if n is None:
            await chat.send_message("Mandame un número, por ejemplo 150000.")
            return
        db.pagar(pid, est["idx"], monto=n)
        context.user_data.pop("esperando", None)
        await menu_cuota(update, pid, est["idx"])
    elif tipo == "monto":
        n = numero(t)
        if n is None:
            await chat.send_message("Mandame un número, por ejemplo 150000.")
            return
        db.editar_cuota(pid, est["idx"], monto=n)
        context.user_data.pop("esperando", None)
        await menu_cuota(update, pid, est["idx"])
    elif tipo == "venc":
        f = parse_fecha(t)
        if f is None:
            await chat.send_message("No entendí la fecha. Probá con 20/12/2026 o 20/12.")
            return
        db.editar_cuota(pid, est["idx"], vencimiento=f)
        context.user_data.pop("esperando", None)
        await menu_cuota(update, pid, est["idx"])
    elif tipo == "addcuota":
        monto = None if t == "." else numero(t)
        if t != "." and monto is None:
            await chat.send_message("Mandame un número o . para el monto habitual.")
            return
        db.agregar_cuota(pid, monto=monto)
        context.user_data.pop("esperando", None)
        await chat.send_message("➕ Cuota agregada.")
        await mostrar_deudor(update, pid)


# ---------- Arranque ----------

def main():
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler(["start", "ayuda"], cmd_ayuda))
    app.add_handler(CommandHandler("mes", cmd_mes))
    app.add_handler(CommandHandler("lista", cmd_lista))
    app.add_handler(CommandHandler("nuevo", cmd_nuevo))
    app.add_handler(CommandHandler("cancelar", cmd_cancelar))
    app.add_handler(CallbackQueryHandler(botones))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, texto))

    h, m = (int(x) for x in HORA.split(":"))
    app.job_queue.run_daily(recordatorio, time=dtime(h, m, tzinfo=db.TZ), name="diario")
    app.job_queue.run_repeating(latido, interval=60, first=1, name="latido")

    if not CHAT_ID:
        logging.warning("Falta TELEGRAM_CHAT_ID: mandale /id al bot y copiá el número en el .env")
    logging.info("Bot en marcha. Recordatorio diario a las %s", HORA)
    app.run_polling()


if __name__ == "__main__":
    main()
