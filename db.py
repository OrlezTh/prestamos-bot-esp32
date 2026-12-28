"""Acceso a Supabase. Lo usan tanto la API (main.py) como el bot (bot.py).

Modelo: prestamos -> cuotas (monto + vencimiento) -> pagos (pueden ser parciales).
Una cuota está pagada cuando la suma de sus pagos alcanza su monto.
"""
import calendar
import os
from datetime import date, datetime
from typing import Optional
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from supabase import create_client

load_dotenv()

DUENOS = ["thiago", "nestor", "facundo"]
MAX_CUOTAS = 12
TZ = ZoneInfo("America/Argentina/Buenos_Aires")

_cliente = None


def sb():
    global _cliente
    if _cliente is None:
        _cliente = create_client(
            os.environ["SUPABASE_URL"], os.environ["SUPABASE_SERVICE_KEY"]
        )
    return _cliente


class ErrorDatos(Exception):
    def __init__(self, status: int, detalle: str):
        super().__init__(detalle)
        self.status = status
        self.detalle = detalle


def registrar_latido(servicio: str):
    """Avisa a Supabase que el servicio sigue prendido (lo lee resumen_esp32)."""
    sb().rpc("registrar_latido", {"p_servicio": servicio}).execute()


# ---------- Fechas y formato ----------

def hoy() -> date:
    return datetime.now(TZ).date()


def ultimo_dia(anio: int, mes: int) -> int:
    return calendar.monthrange(anio, mes)[1]


def sumar_meses(base: date, n: int, dia: Optional[int] = None) -> date:
    """base + n meses, conservando el día (o `dia`) y ajustándolo al fin de mes si hace falta."""
    anio, mes0 = divmod(base.year * 12 + (base.month - 1) + n, 12)
    mes = mes0 + 1
    return date(anio, mes, min(dia or base.day, ultimo_dia(anio, mes)))


def a_fecha(valor, campo: str = "fecha") -> date:
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    try:
        return date.fromisoformat(str(valor)[:10])
    except ValueError:
        raise ErrorDatos(400, f"{campo} inválida (formato AAAA-MM-DD)")


def plata(n) -> str:
    return "$" + f"{int(n):,}".replace(",", ".")


# ---------- Armado del formato que usan el front y el bot ----------

def _armar_cuota(c: dict) -> dict:
    pagos = sorted(c.get("pagos") or [], key=lambda x: (x["fecha"], x["created_at"]))
    cobrado = sum(x["monto"] for x in pagos)
    saldo = max(c["monto"] - cobrado, 0)
    pagada = saldo == 0
    venc = date.fromisoformat(c["vencimiento"])
    return {
        "Cuota": c["numero"],
        "Total": c["monto"],
        "Cobrado": cobrado,
        "Saldo": saldo,
        "Pagado": pagada,
        "Estado": "pagada" if pagada else ("parcial" if cobrado > 0 else "pendiente"),
        "Vencimiento": c["vencimiento"],
        "Mes": venc.month,
        "Dia": venc.day,
        "Atrasada": (not pagada) and venc < hoy(),
        "Comentario": c["comentario"],
        "Pagos": [
            {"id": x["id"], "Monto": x["monto"], "Fecha": x["fecha"], "Comentario": x["comentario"]}
            for x in pagos
        ],
    }


def _armar(p: dict) -> dict:
    cuotas = [_armar_cuota(c) for c in sorted(p.get("cuotas") or [], key=lambda c: c["numero"])]
    return {
        "id": p["id"],
        "Dueno": p["dueno"],
        "Nombre": p["nombre"],
        "Apellido": p["apellido"],
        "Prestado": p["prestado"],
        "Cuota_monto": p["cuota_monto"],
        "Cuotas": cuotas,
        "Cantidad_cuotas": len(cuotas),
        "Monto_total": sum(c["Total"] for c in cuotas),
        "Cobrado": sum(c["Cobrado"] for c in cuotas),
        "Falta": sum(c["Saldo"] for c in cuotas),
    }


_SELECT = "*, cuotas(*, pagos(*))"


# ---------- Lectura ----------

def listar(dueno: Optional[str] = None) -> list:
    q = sb().table("prestamos").select(_SELECT).order("created_at")
    if dueno:
        q = q.eq("dueno", dueno)
    return [_armar(p) for p in q.execute().data]


def obtener(prestamo_id: str) -> dict:
    try:
        filas = sb().table("prestamos").select(_SELECT).eq("id", prestamo_id).execute().data
    except Exception:
        filas = []  # id con formato inválido
    if not filas:
        raise ErrorDatos(404, "Deudor no encontrado")
    return _armar(filas[0])


def _cuota(prestamo_id: str, idx: int) -> dict:
    """Fila de cuotas (con sus pagos) en la posición idx, ordenadas por número."""
    try:
        filas = (
            sb().table("cuotas").select("*, pagos(*)")
            .eq("prestamo_id", prestamo_id).order("numero").execute().data
        )
    except Exception:
        filas = []
    if not filas:
        obtener(prestamo_id)  # 404 si el deudor no existe
    if not 0 <= idx < len(filas):
        raise ErrorDatos(404, "Cuota no encontrada")
    return filas[idx]


def _cobrado(fila: dict) -> int:
    return sum(x["monto"] for x in fila.get("pagos") or [])


def pendientes(hasta: date, dueno: Optional[str] = None) -> list:
    """[(prestamo, idx, cuota)] con saldo por cobrar y vencimiento <= hasta (incluye atrasadas)."""
    out = []
    for p in listar(dueno):
        for i, c in enumerate(p["Cuotas"]):
            if not c["Pagado"] and date.fromisoformat(c["Vencimiento"]) <= hasta:
                out.append((p, i, c))
    out.sort(key=lambda x: (x[2]["Vencimiento"], x[0]["Apellido"].lower()))
    return out


def resumen() -> dict:
    """Por dueño: personas con cuotas sin cobrar que vencen hasta fin de este mes (o atrasadas)."""
    h = hoy()
    hasta = date(h.year, h.month, ultimo_dia(h.year, h.month))
    cuenta = {d: 0 for d in DUENOS}
    for p in listar():
        if any(not c["Pagado"] and date.fromisoformat(c["Vencimiento"]) <= hasta for c in p["Cuotas"]):
            cuenta[p["Dueno"]] = cuenta.get(p["Dueno"], 0) + 1
    return cuenta


# ---------- Deudores ----------

def crear(nombre, apellido, prestado, cantidad_cuotas, cuota_monto, primer_vencimiento, dueno="thiago") -> dict:
    # se valida también acá porque el bot llama a crear() sin pasar por la API
    if not 1 <= cantidad_cuotas <= MAX_CUOTAS:
        raise ErrorDatos(400, f"Las cuotas tienen que ser entre 1 y {MAX_CUOTAS}")
    if cuota_monto <= 0:
        raise ErrorDatos(400, "El monto de la cuota tiene que ser mayor a 0")
    if prestado < 0:
        raise ErrorDatos(400, "El monto prestado no puede ser negativo")
    if not nombre.strip() or not apellido.strip():
        raise ErrorDatos(400, "Faltan el nombre o el apellido")
    if dueno not in DUENOS:
        raise ErrorDatos(400, "Dueño inválido")
    primero = a_fecha(primer_vencimiento, "primer_vencimiento")
    nuevo_id = sb().rpc("crear_prestamo", {
        "p_dueno": dueno,
        "p_nombre": nombre.strip(),
        "p_apellido": apellido.strip(),
        "p_prestado": prestado,
        "p_cantidad_cuotas": cantidad_cuotas,
        "p_cuota_monto": cuota_monto,
        "p_primer_vencimiento": primero.isoformat(),
    }).execute().data
    return obtener(nuevo_id)


def editar(prestamo_id, nombre, apellido, prestado, cuota_monto=None, primer_vencimiento=None):
    p = obtener(prestamo_id)
    cambios = {"nombre": nombre.strip(), "apellido": apellido.strip(), "prestado": prestado}
    if cuota_monto is not None:
        cambios["cuota_monto"] = cuota_monto
    sb().table("prestamos").update(cambios).eq("id", prestamo_id).execute()

    primero = a_fecha(primer_vencimiento, "primer_vencimiento") if primer_vencimiento else None
    for i, c in enumerate(p["Cuotas"], start=1):
        nuevo = {}
        if cuota_monto is not None and c["Cobrado"] == 0:  # solo cuotas sin pagos
            nuevo["monto"] = cuota_monto
        if primero:
            nuevo["vencimiento"] = sumar_meses(primero, i - 1).isoformat()
        if nuevo:
            sb().table("cuotas").update(nuevo).eq("prestamo_id", prestamo_id).eq("numero", c["Cuota"]).execute()


def borrar(prestamo_id: str):
    obtener(prestamo_id)
    sb().table("prestamos").delete().eq("id", prestamo_id).execute()  # cuotas y pagos en cascada


# ---------- Cuotas ----------

def agregar_cuota(prestamo_id, monto=None, vencimiento=None):
    p = obtener(prestamo_id)
    cuotas = p["Cuotas"]
    if monto is None:
        monto = p["Cuota_monto"]
    if vencimiento:
        v = a_fecha(vencimiento, "vencimiento")
    elif cuotas:
        ultimo = date.fromisoformat(cuotas[-1]["Vencimiento"])
        ancla = date.fromisoformat(cuotas[0]["Vencimiento"]).day
        v = sumar_meses(ultimo, 1, ancla)
    else:
        v = hoy()
    sb().table("cuotas").insert({
        "prestamo_id": prestamo_id,
        "numero": len(cuotas) + 1,
        "monto": monto,
        "vencimiento": v.isoformat(),
    }).execute()


def comentar(prestamo_id: str, idx: int, texto: str) -> str:
    c = _cuota(prestamo_id, idx)
    texto = (texto or "").strip()
    sb().table("cuotas").update({"comentario": texto or None}).eq("id", c["id"]).execute()
    return texto


def editar_cuota(prestamo_id: str, idx: int, **campos):
    """campos posibles: monto, vencimiento. Solo se tocan los que vienen."""
    c = _cuota(prestamo_id, idx)
    cambios = {}
    if "monto" in campos:
        m = campos["monto"]
        if m is None or m < 0:
            raise ErrorDatos(400, "Monto inválido")
        cobrado = _cobrado(c)
        if m < cobrado:
            raise ErrorDatos(400, f"Esa cuota ya tiene {plata(cobrado)} cobrados: el monto no puede ser menor")
        cambios["monto"] = m
    if campos.get("vencimiento"):
        cambios["vencimiento"] = a_fecha(campos["vencimiento"], "vencimiento").isoformat()
    if cambios:
        sb().table("cuotas").update(cambios).eq("id", c["id"]).execute()


def borrar_cuota(prestamo_id: str, idx: int):
    c = _cuota(prestamo_id, idx)
    sb().table("cuotas").delete().eq("id", c["id"]).execute()  # sus pagos se borran en cascada
    # renumera en orden ascendente (no choca con la restricción unique)
    resto = (
        sb().table("cuotas").select("id, numero").eq("prestamo_id", prestamo_id).order("numero").execute().data
    )
    for i, fila in enumerate(resto, start=1):
        if fila["numero"] != i:
            sb().table("cuotas").update({"numero": i}).eq("id", fila["id"]).execute()


# ---------- Pagos ----------

def pagar(prestamo_id: str, idx: int, monto=None, fecha=None, comentario=None) -> int:
    """Registra un pago (total o parcial). Sin monto, paga todo el saldo. Devuelve el saldo que queda."""
    c = _cuota(prestamo_id, idx)
    saldo = c["monto"] - _cobrado(c)
    if saldo <= 0:
        raise ErrorDatos(400, "Esa cuota ya está pagada")
    if monto is None:
        monto = saldo
    if monto <= 0:
        raise ErrorDatos(400, "El monto tiene que ser mayor a 0")
    if monto > saldo:
        raise ErrorDatos(400, f"El monto supera el saldo de la cuota ({plata(saldo)})")
    sb().table("pagos").insert({
        "cuota_id": c["id"],
        "monto": monto,
        "fecha": a_fecha(fecha or hoy()).isoformat(),
        "comentario": (comentario or "").strip() or None,
    }).execute()
    return saldo - monto


def deshacer_pago(prestamo_id: str, idx: int, pago_id: str):
    c = _cuota(prestamo_id, idx)
    if pago_id not in [x["id"] for x in c.get("pagos") or []]:
        raise ErrorDatos(404, "Pago no encontrado")
    sb().table("pagos").delete().eq("id", pago_id).execute()
