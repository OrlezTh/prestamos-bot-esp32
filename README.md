# 💰 Bot y página para cobrar préstamos

Si prestás plata y te la devuelven en cuotas, esto te ayuda a **no olvidarte de quién te debe**.

- 🌐 Una **página** para anotar préstamos y marcar lo que te pagan.
- 🤖 Un **bot de Telegram** que todos los días te avisa qué hay que cobrar.

## 📚 Índice

1. [Cómo funciona](#-cómo-funciona)
2. [Qué necesitás](#-qué-necesitás)
3. [Instalación paso a paso](#-instalación-paso-a-paso)
4. [Cómo prenderlo](#-cómo-prenderlo)
5. [Cómo usarlo](#-cómo-usarlo)
6. [Si algo falla](#-si-algo-falla)
7. [Qué es cada archivo](#-qué-es-cada-archivo)

---

## 🧠 Cómo funciona

Pensalo como un cuaderno:

```
   🌐 Página  ─┐
               ├──>  📒 Supabase (el cuaderno, en internet)
   🤖 Bot     ─┘
```

La página y el bot leen y escriben en el **mismo cuaderno**. Lo que anotás en uno aparece en el otro.

---

## 🎒 Qué necesitás

| Cosa | Para qué sirve | Dónde se consigue |
|---|---|---|
| Una compu con Windows | Para prender todo | — |
| Python 3.10 o más nuevo | Hace andar el programa | https://www.python.org/downloads/ |
| Cuenta de Supabase | Guarda los datos | https://supabase.com |
| Telegram | Para hablar con el bot | https://telegram.org |

> ⚠️ Al instalar Python, marcá la casilla **"Add Python to PATH"**.

---

## 🪜 Instalación paso a paso

### Paso 1: bajá el proyecto

En GitHub tocá el botón verde **Code** → **Download ZIP**. Después descomprimilo.

### Paso 2: abrí la terminal en la carpeta

Entrá a la carpeta del proyecto, hacé clic en la barra de direcciones, escribí `cmd` y apretá **Enter**. Se abre una ventana negra.

### Paso 3: instalá las piezas

Copiá esto en la ventana negra y apretá **Enter**:

```bash
python -m pip install -r requirements.txt
```

### Paso 4: conectá el cuaderno (Supabase)

La base de datos **ya está creada en Supabase**, no hay que armar nada. Tiene tres tablas:

| Tabla | Qué guarda |
|---|---|
| `prestamos` | Quién debe y cuánto se le prestó |
| `cuotas` | Cada cuota, con su monto y fecha |
| `pagos` | Cada pago que te hicieron |

Solo tenés que entrar a tu proyecto de Supabase, ir a **Project Settings** y copiar dos cosas: la **URL** del proyecto y la clave secreta (**service_role** o **secret key**, en **API Keys**).

### Paso 5: creá el bot de Telegram

1. En Telegram buscá **@BotFather**.
2. Mandale `/newbot`.
3. Elegí un nombre. El usuario tiene que terminar en `bot`.
4. Te va a dar un **token** (un texto largo). Guardalo.

### Paso 6: completá tus claves

En la ventana negra escribí:

```bash
copy .env.example .env
notepad .env
```

Completá cada renglón y guardá:

| Renglón | Qué poner |
|---|---|
| `SUPABASE_URL` | La URL de tu proyecto |
| `SUPABASE_SERVICE_KEY` | La clave secreta de Supabase |
| `PRESTAMOS_USUARIO` | El usuario para entrar a la página |
| `PRESTAMOS_CLAVE` | La contraseña que vos quieras |
| `TELEGRAM_TOKEN` | El token de BotFather |
| `TELEGRAM_CHAT_ID` | Dejalo vacío por ahora |
| `HORA_RECORDATORIO` | A qué hora querés el aviso, por ejemplo `09:00` |
| `BOT_DUENO` | De quién son los préstamos: `thiago`, `nestor` o `facundo` |

> 🔒 El archivo `.env` es como la llave de tu casa: **no se lo pases a nadie ni lo subas a GitHub**.

### Paso 7: decile al bot quién sos

1. Hacé doble clic en `iniciar.bat`.
2. En Telegram abrí tu bot y mandale `/id`.
3. Copiá el número que te contesta.
4. Pegalo en `TELEGRAM_CHAT_ID` dentro del `.env` y guardá.
5. Cerrá las ventanas negras y abrí `iniciar.bat` otra vez.

✅ **¡Listo!** El bot ahora solo te hace caso a vos.

---

## ▶️ Cómo prenderlo

1. Doble clic en **`iniciar.bat`**.
2. Se abren dos ventanas negras. **No las cierres.**
3. Abrí http://127.0.0.1:8000 en el navegador.

> 💡 Si apagás la compu o cerrás las ventanas, **no llegan los avisos**. La página funciona solo en la compu donde la prendiste.

---

## 🕹️ Cómo usarlo

### En el bot

| Escribís | Pasa esto |
|---|---|
| `/ayuda` | Te muestra los comandos |
| `/nuevo` | Anotás un préstamo, contestando preguntas |
| `/lista` | Ves a todos los que te deben |
| `/mes` | Ves lo que hay que cobrar este mes |
| `/mes 12` | Lo mismo, pero hasta diciembre |
| `/cancelar` | Cortás lo que estabas haciendo |

Los botones de cada aviso:

- ✅ **Cobrado:** te pagó toda la cuota.
- 💰 **Parcial:** te pagó una parte.
- ❌ **No cobrado:** no te pagó, y podés dejar una nota.
- ⚙️ **Más:** cambiar monto o fecha, borrar o deshacer un pago.

### En la página

1. Entrá con tu usuario y contraseña.
2. Elegí de quién querés ver los préstamos.
3. Completá el formulario de arriba y tocá **Guardar**.
4. Cuando te paguen, tocá **Cobrar** o **Pagar**.

---

## 🆘 Si algo falla

| Problema | Qué hacer |
|---|---|
| `python` no se reconoce | Reinstalá Python marcando **Add Python to PATH** |
| `Falta PRESTAMOS_CLAVE en el .env` | Completá ese renglón |
| El bot no contesta | Revisá que su ventana esté abierta y que el `TELEGRAM_CHAT_ID` sea el tuyo |
| La página dice que no puede conectar | Abrí `iniciar.bat` |
| "Demasiados intentos" | Esperá un minuto |

---

## 🗂️ Qué es cada archivo

| Archivo | Qué hace |
|---|---|
| `bot.py` | El bot de Telegram |
| `main.py` | El servidor de la página |
| `index.html` | Lo que ves en la página |
| `db.py` | Habla con Supabase |
| `iniciar.bat` | Prende todo con doble clic |
| `run.py` | Otra forma de prender todo: `python run.py` |
| `requirements.txt` | La lista de piezas a instalar |
| `.env.example` | El molde para tu `.env` |
| `.gitignore` | Lo que Git no tiene que subir |
