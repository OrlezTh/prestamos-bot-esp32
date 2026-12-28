from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated, Literal, Optional
import os
import base64
import hashlib
import hmac
import secrets
import time

from dotenv import load_dotenv

load_dotenv()

import db  # noqa: E402  (después de load_dotenv)

# iniciar: python -m uvicorn main:app --reload

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(db.ErrorDatos)
def manejar_error_datos(request: Request, exc: db.ErrorDatos):
    return JSONResponse(status_code=exc.status, content={"detail": exc.detalle})


@app.exception_handler(RequestValidationError)
def manejar_validacion(request: Request, exc: RequestValidationError):
    # la página muestra "detail" como texto, así que se arma un mensaje legible
    campos = ", ".join(str(e["loc"][-1]) for e in exc.errors())
    return JSONResponse(status_code=422, content={"detail": f"Dato inválido en: {campos}"})


# ---------- Login y sesión ----------

USUARIO = os.environ.get("PRESTAMOS_USUARIO", "Thiago")
CLAVE = os.environ.get("PRESTAMOS_CLAVE")
if not CLAVE:
    raise RuntimeError("Falta PRESTAMOS_CLAVE en el .env")
DURACION_SESION = 60 * 60 * 24 * 30  # la sesión dura 30 días


def _secreto():
    env = os.environ.get("PRESTAMOS_SECRETO")
    if env:
        return env.encode()
    ruta = os.path.join(BASE_DIR, "secreto.key")
    if not os.path.exists(ruta):
        with open(ruta, "w") as f:
            f.write(secrets.token_hex(32))
    with open(ruta, "r") as f:
        return f.read().strip().encode()


SECRETO = _secreto()


def crear_token(usuario):
    cuerpo = base64.urlsafe_b64encode(
        f"{usuario}|{int(time.time()) + DURACION_SESION}".encode()).decode()
    firma = hmac.new(SECRETO, cuerpo.encode(), hashlib.sha256).hexdigest()
    return f"{cuerpo}.{firma}"


def verificar_token(token):
    try:
        cuerpo, firma = token.split(".")
        esperada = hmac.new(SECRETO, cuerpo.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(firma, esperada):
            return None
        usuario, vence = base64.urlsafe_b64decode(cuerpo.encode()).decode().split("|")
        return usuario if int(vence) > time.time() else None
    except Exception:
        return None


def exigir_sesion(authorization: Optional[str] = Header(None)):
    if authorization and authorization.startswith("Bearer "):
        usuario = verificar_token(authorization[7:])
        if usuario:
            return usuario
    raise HTTPException(status_code=401, detail="Sesión no válida")


# todas las rutas de datos van en este router y exigen sesión
privado = APIRouter(dependencies=[Depends(exigir_sesion)])


class Login(BaseModel):
    usuario: str
    clave: str


intentos = {}  # ip -> (fallos seguidos, bloqueado hasta)


@app.post("/login")
def login(datos: Login, request: Request):
    ip = request.client.host if request.client else "?"
    fallos, hasta = intentos.get(ip, (0, 0))
    if hasta > time.time():
        raise HTTPException(status_code=429, detail="Demasiados intentos. Probá de nuevo en un minuto")
    ok_usuario = hmac.compare_digest(datos.usuario.strip().lower().encode(), USUARIO.lower().encode())
    ok_clave = hmac.compare_digest(datos.clave.encode(), CLAVE.encode())
    if not (ok_usuario and ok_clave):
        fallos += 1
        intentos[ip] = (0, time.time() + 60) if fallos >= 5 else (fallos, 0)
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")
    intentos.pop(ip, None)
    return {"token": crear_token(USUARIO)}


@privado.get("/sesion")
def sesion(usuario: str = Depends(exigir_sesion)):
    return {"usuario": usuario}


# ---------- Modelos ----------

Nombre = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
MONTO_MAX = 1_000_000_000_000


class Prestamo(BaseModel):
    nombre: Nombre
    apellido: Nombre
    prestado: int = Field(ge=0, le=MONTO_MAX)
    cantidad_cuotas: int = Field(ge=1, le=db.MAX_CUOTAS)
    cuota_monto: int = Field(gt=0, le=MONTO_MAX)
    primer_vencimiento: str  # AAAA-MM-DD: fecha de la primera cuota; las demás suman +1 mes
    dueno: Literal["thiago", "nestor", "facundo"] = "thiago"


class PrestamoEditar(BaseModel):
    nombre: Nombre
    apellido: Nombre
    prestado: int = Field(ge=0, le=MONTO_MAX)
    # si viene, se aplica a las cuotas que todavía no tienen pagos
    cuota_monto: Optional[int] = Field(None, ge=0, le=MONTO_MAX)
    # si viene, reasigna el vencimiento de TODAS las cuotas a partir de esta fecha
    primer_vencimiento: Optional[str] = None


class CuotaNueva(BaseModel):
    monto: Optional[int] = Field(None, ge=0, le=MONTO_MAX)  # si no viene, usa Cuota_monto
    vencimiento: Optional[str] = None   # si no viene, es 1 mes después de la última cuota


class CuotaEditar(BaseModel):
    monto: int = Field(ge=0, le=MONTO_MAX)
    vencimiento: Optional[str] = None


class CuotaComentario(BaseModel):
    comentario: str = Field("", max_length=500)


class PagoNuevo(BaseModel):
    monto: Optional[int] = Field(None, gt=0, le=MONTO_MAX)  # si no viene, paga todo el saldo
    fecha: Optional[str] = None         # si no viene, hoy
    comentario: Optional[str] = Field(None, max_length=500)


# ---------- Deudores ----------

@privado.get("/prestamos")
def obtener_prestamos(dueno: Optional[str] = None):
    return db.listar(dueno)


@privado.get("/resumen")
def resumen():
    """Por cada dueño: cuántas personas tienen cuotas por cobrar este mes (o atrasadas)."""
    return db.resumen()


@privado.post("/prestamos")
def crear_prestamo(prestamo: Prestamo):
    nuevo = db.crear(
        prestamo.nombre, prestamo.apellido, prestamo.prestado, prestamo.cantidad_cuotas,
        prestamo.cuota_monto, prestamo.primer_vencimiento, prestamo.dueno,
    )
    return {"mensaje": "¡Registro agregado exitosamente!", "registro": nuevo}


@privado.put("/prestamos/{prestamo_id}")
def editar_prestamo(prestamo_id: str, cambios: PrestamoEditar):
    db.editar(prestamo_id, cambios.nombre, cambios.apellido, cambios.prestado,
              cambios.cuota_monto, cambios.primer_vencimiento)
    return {"mensaje": "Deudor actualizado"}


@privado.delete("/prestamos/{prestamo_id}")
def borrar_prestamo(prestamo_id: str):
    db.borrar(prestamo_id)
    return {"mensaje": "Deudor borrado"}


# ---------- Cuotas ----------

@privado.post("/prestamos/{prestamo_id}/cuotas")
def agregar_cuota(prestamo_id: str, cuota: CuotaNueva):
    db.agregar_cuota(prestamo_id, cuota.monto, cuota.vencimiento)
    return {"mensaje": "Cuota agregada"}


@privado.put("/prestamos/{prestamo_id}/cuotas/{cuota_idx}")
def editar_cuota(prestamo_id: str, cuota_idx: int, cambios: CuotaEditar):
    db.editar_cuota(prestamo_id, cuota_idx, monto=cambios.monto, vencimiento=cambios.vencimiento)
    return {"mensaje": "Cuota actualizada"}


@privado.patch("/prestamos/{prestamo_id}/cuotas/{cuota_idx}/comentario")
def comentar_cuota(prestamo_id: str, cuota_idx: int, datos_comentario: CuotaComentario):
    texto = db.comentar(prestamo_id, cuota_idx, datos_comentario.comentario)
    return {"mensaje": "Comentario actualizado", "Comentario": texto}


@privado.delete("/prestamos/{prestamo_id}/cuotas/{cuota_idx}")
def borrar_cuota(prestamo_id: str, cuota_idx: int):
    db.borrar_cuota(prestamo_id, cuota_idx)
    return {"mensaje": "Cuota borrada"}


# ---------- Pagos ----------

@privado.post("/prestamos/{prestamo_id}/cuotas/{cuota_idx}/pagos")
def registrar_pago(prestamo_id: str, cuota_idx: int, pago: PagoNuevo):
    saldo = db.pagar(prestamo_id, cuota_idx, pago.monto, pago.fecha, pago.comentario)
    return {"mensaje": "Pago registrado", "Saldo": saldo}


@privado.delete("/prestamos/{prestamo_id}/cuotas/{cuota_idx}/pagos/{pago_id}")
def deshacer_pago(prestamo_id: str, cuota_idx: int, pago_id: str):
    db.deshacer_pago(prestamo_id, cuota_idx, pago_id)
    return {"mensaje": "Pago deshecho"}


app.include_router(privado)


@app.get("/thiago_prestamos")
def home_thiago():
    return FileResponse(os.path.join(BASE_DIR, "index.html"))


@app.get("/nestor_prestamos")
def home_nestor():
    return FileResponse(os.path.join(BASE_DIR, "index.html"))


@app.get("/")
def home():
    return FileResponse(os.path.join(BASE_DIR, "index.html"))
