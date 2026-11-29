import hmac
import json
import os
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape


from flask import (
    Flask,
    abort,
    redirect,
    render_template_string,
    request,
    send_file,
    session,
    url_for,
)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import select
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


app = Flask(__name__)

# Estas claves se configuran como variables de entorno en Render.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("RENDER") == "true"

# Render proporciona DATABASE_URL. SQLite sirve como alternativa local.
database_url = os.environ.get("DATABASE_URL", "sqlite:///inventario.db")
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)


LOGIN_HTML = """
<!doctype html>
<html lang="es">
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Iniciar sesión</title>
    <style>
        body {
            font-family: Arial, sans-serif;
            background: #f4f6f9;
            padding: 30px;
            color: #263238;
        }
        main {
            background: white;
            padding: 24px;
            border-radius: 12px;
            max-width: 380px;
            margin: 40px auto;
            box-shadow: 0 4px 10px #0001;
        }
        input, button {
            box-sizing: border-box;
            width: 100%;
            padding: 10px;
            margin: 8px 0;
            border-radius: 6px;
            border: 1px solid #ccc;
        }
        button {
            background: #2c3e50;
            color: white;
            border: 0;
            cursor: pointer;
        }
        .error {
            color: #b03a2e;
        }
    </style>
</head>
<body>
    <main>
        <h1>Iniciar sesión</h1>
        {% if error %}
            <p class="error">{{ error }}</p>
        {% endif %}
        <form method="post">
            <label>
                Usuario
                <input name="usuario" required autocomplete="username">
            </label>
            <label>
                Contraseña
                <input name="contrasena" type="password" required
                       autocomplete="current-password">
            </label>
            <button type="submit">Entrar</button>
        </form>
    </main>
</body>
</html>
"""


@app.before_request
def proteger_aplicacion():
    if not app.config["SECRET_KEY"]:
        abort(503, description="Falta configurar SECRET_KEY.")

    if request.endpoint == "login":
        return

    if not session.get("autenticado"):
        return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    usuario_correcto = os.environ.get("APP_USERNAME", "")
    contrasena_correcta = os.environ.get("APP_PASSWORD", "")

    if not usuario_correcto or not contrasena_correcta:
        abort(
            503,
            description="Faltan APP_USERNAME o APP_PASSWORD en la configuración.",
        )

    error = None

    if request.method == "POST":
        usuario = request.form.get("usuario", "")
        contrasena = request.form.get("contrasena", "")

        usuario_valido = hmac.compare_digest(
            usuario.encode("utf-8"),
            usuario_correcto.encode("utf-8"),
        )
        contrasena_valida = hmac.compare_digest(
            contrasena.encode("utf-8"),
            contrasena_correcta.encode("utf-8"),
        )

        if usuario_valido and contrasena_valida:
            session.clear()
            session["autenticado"] = True
            return redirect(url_for("inicio"))

        error = "Usuario o contraseña incorrectos."

    return render_template_string(LOGIN_HTML, error=error)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


class Producto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(160), nullable=False)
    cantidad = db.Column(db.Integer, nullable=False, default=0)
    precio = db.Column(db.Float, nullable=False, default=0)


class Finanzas(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    efectivo = db.Column(db.Float, nullable=False, default=0)
    banco = db.Column(db.Float, nullable=False, default=0)


class Venta(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    cliente = db.Column(db.String(160), nullable=False)
    telefono = db.Column(db.String(60), nullable=True)
    forma_pago = db.Column(db.String(30), nullable=False)
    total = db.Column(db.Float, nullable=False)
    creada = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    detalles = db.relationship(
        "DetalleVenta",
        backref="venta",
        cascade="all, delete-orphan",
        lazy=True,
    )


class DetalleVenta(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    venta_id = db.Column(db.Integer, db.ForeignKey("venta.id"), nullable=False)
    producto_id = db.Column(db.Integer, nullable=True)
    producto_nombre = db.Column(db.String(160), nullable=False)
    cantidad = db.Column(db.Integer, nullable=False)
    precio_unitario = db.Column(db.Float, nullable=False)
    subtotal = db.Column(db.Float, nullable=False)


def importar_json_si_base_vacia():
    """Importa inventario.json y finanzas.json una sola vez, si existen."""
    if db.session.scalar(select(db.func.count()).select_from(Producto)) == 0:
        ruta = Path("inventario.json")
        if ruta.is_file():
            try:
                productos = json.loads(ruta.read_text(encoding="utf-8"))
                for item in productos:
                    db.session.add(
                        Producto(
                            nombre=str(item["nombre"]).strip(),
                            cantidad=int(item["cantidad"]),
                            precio=float(item["precio"]),
                        )
                    )
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                json.JSONDecodeError,
            ):
                app.logger.exception("No se pudo importar inventario.json")

    if db.session.get(Finanzas, 1) is None:
        ruta = Path("finanzas.json")
        datos = {"efectivo": 0, "banco": 0}

        if ruta.is_file():
            try:
                datos.update(json.loads(ruta.read_text(encoding="utf-8")))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                app.logger.exception("No se pudo importar finanzas.json")

        db.session.add(
            Finanzas(
                id=1,
                efectivo=float(datos["efectivo"]),
                banco=float(datos["banco"]),
            )
        )

    db.session.commit()


with app.app_context():
    db.create_all()
    importar_json_si_base_vacia()


def leer_finanzas():
    datos = db.session.get(Finanzas, 1)

    if datos is None:
        datos = Finanzas(id=1, efectivo=0, banco=0)
        db.session.add(datos)
        db.session.commit()

    return datos


def dinero_formulario(campo):
    try:
        valor = float(request.form[campo])
        if valor < 0:
            raise ValueError
        return valor
    except (KeyError, ValueError):
        abort(
            400,
            description=f"El valor de {campo} debe ser un número igual o mayor que cero.",
        )


def cantidad_formulario():
    try:
        valor = int(request.form["cantidad"])
        if valor < 0:
            raise ValueError
        return valor
    except (KeyError, ValueError):
        abort(
            400,
            description="La cantidad debe ser un número entero igual o mayor que cero.",
        )


INVENTARIO_HTML = """
<!doctype html>
<html lang="es">
<head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta charset="utf-8">
<title>Inventario Pro</title>
<style>
body{font-family:Arial,sans-serif;background:#f4f6f9;margin:0;padding:20px;color:#263238}
h1{text-align:center;color:#2c3e50}
.card{background:white;padding:15px;border-radius:12px;box-shadow:0 4px 10px #0001;margin:0 auto 20px;max-width:1000px;overflow-x:auto}
.btn,button{display:inline-block;background:#2c3e50;color:white;padding:8px 12px;text-decoration:none;border:0;border-radius:6px;font-size:14px;cursor:pointer}
button{background:#27ae60}
.danger{background:#b03a2e}
table{width:100%;border-collapse:collapse;min-width:600px}
th{background:#2c3e50;color:white;padding:10px}
td{padding:8px;text-align:center}
tr:nth-child(even){background:#f2f2f2}
input{box-sizing:border-box;padding:9px;margin:4px;border-radius:6px;border:1px solid #ccc}
form.add{display:flex;flex-wrap:wrap;gap:4px}
form.add input{flex:1;min-width:130px}
.actions{display:flex;justify-content:center;gap:5px}
.center{text-align:center}
</style>
</head>
<body>
<h1>📦 J.A Comercial</h1>
<div class="center" style="margin-bottom:20px">
    <a class="btn" href="{{ url_for('dashboard') }}">📊 Dashboard</a>
    <a class="btn" href="{{ url_for('nueva_venta') }}">🛒 Nueva Venta</a>
    <a class="btn" href="{{ url_for('historial_ventas') }}">🧾 Ventas</a>
    <a class="btn" href="{{ url_for('finanzas') }}">💰 Finanzas</a>
    <form method="post" action="{{ url_for('logout') }}" style="display:inline">
        <button type="submit">Cerrar sesión</button>
    </form>
</div>
<div class="card">
    <h3>Total General: ${{ "%.2f"|format(total_general) }}</h3>
</div>
<div class="card">
<table>
<tr><th>Nombre</th><th>Cantidad</th><th>Precio</th><th>Total</th><th>Acciones</th></tr>
{% for item in inventario %}
<tr>
    <td>{{ item.nombre }}</td>
    <td>{{ item.cantidad }}</td>
    <td>${{ "%.2f"|format(item.precio) }}</td>
    <td>${{ "%.2f"|format(item.cantidad * item.precio) }}</td>
    <td>
        <div class="actions">
            <a class="btn" href="{{ url_for('editar', producto_id=item.id) }}">✏️</a>
            <form method="post" action="{{ url_for('eliminar', producto_id=item.id) }}"
                  onsubmit="return confirm('¿Eliminar este producto?')">
                <button class="danger" type="submit">❌</button>
            </form>
        </div>
    </td>
</tr>
{% else %}
<tr><td colspan="5">Todavía no hay productos.</td></tr>
{% endfor %}
</table>
</div>
<div class="card">
    <h3>➕ Agregar Producto</h3>
    <form class="add" method="post" action="{{ url_for('agregar') }}">
        <input name="nombre" placeholder="Nombre" maxlength="160" required>
        <input name="cantidad" type="number" min="0" step="1" placeholder="Cantidad" required>
        <input name="precio" type="number" min="0" step="0.01" placeholder="Precio" required>
        <button type="submit">Agregar</button>
    </form>
</div>
</body>
</html>
"""

DASHBOARD_HTML = """
<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dashboard</title>
<style>
body{font-family:Arial,sans-serif;background:#f4f6f9;margin:0;padding:18px;color:#263238}
h1{text-align:center;color:#2c3e50}
nav,.center{text-align:center;margin:16px 0}
.btn{display:inline-block;background:#2c3e50;color:white;padding:10px 13px;border-radius:6px;text-decoration:none;margin:3px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px;max-width:1100px;margin:20px auto}
.card{background:white;padding:18px;border-radius:12px;box-shadow:0 4px 10px #0001}
.card h2{font-size:15px;color:#566573;margin:0 0 10px}
.numero{font-size:25px;font-weight:bold;color:#2c3e50}
.secciones{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px;max-width:1100px;margin:0 auto}
table{width:100%;border-collapse:collapse}
th,td{padding:9px;text-align:left;border-bottom:1px solid #ddd}
th{background:#2c3e50;color:white}
.alerta{color:#b03a2e;font-weight:bold}
.vacio{color:#687780}
@media(max-width:500px){body{padding:12px}.numero{font-size:21px}}
</style>
</head>
<body>
<h1>📊 Dashboard</h1>

<nav>
    <a class="btn" href="{{ url_for('inicio') }}">📦 Inventario</a>
    <a class="btn" href="{{ url_for('nueva_venta') }}">🛒 Nueva venta</a>
    <a class="btn" href="{{ url_for('historial_ventas') }}">🧾 Ventas</a>
    <a class="btn" href="{{ url_for('finanzas') }}">💰 Finanzas</a>
    <form method="post" action="{{ url_for('logout') }}" style="display:inline">
        <button class="btn" type="submit">Cerrar sesión</button>
    </form>
</nav>

<div class="grid">
    <section class="card">
        <h2>Ventas registradas hoy</h2>
        <div class="numero">RD$ {{ "%.2f"|format(ventas_hoy) }}</div>
    </section>
    <section class="card">
        <h2>Ventas registradas este mes</h2>
        <div class="numero">RD$ {{ "%.2f"|format(ventas_mes) }}</div>
    </section>
    <section class="card">
        <h2>Valor del inventario</h2>
        <div class="numero">RD$ {{ "%.2f"|format(valor_inventario) }}</div>
    </section>
    <section class="card">
        <h2>Pagos pendientes</h2>
        <div class="numero">RD$ {{ "%.2f"|format(total_pendiente) }}</div>
    </section>
</div>

<div class="secciones">
    <section class="card">
        <h2>⚠️ Productos con poco inventario (5 o menos)</h2>
        {% if productos_bajos %}
        <table>
            <tr><th>Producto</th><th>Unidades</th></tr>
            {% for producto in productos_bajos %}
            <tr>
                <td>{{ producto.nombre }}</td>
                <td class="alerta">{{ producto.cantidad }}</td>
            </tr>
            {% endfor %}
        </table>
        {% else %}
        <p class="vacio">No hay productos con poco inventario.</p>
        {% endif %}
    </section>

    <section class="card">
        <h2>🧾 Últimas ventas</h2>
        {% if ultimas_ventas %}
        <table>
            <tr><th>Cliente</th><th>Total</th><th>Pago</th></tr>
            {% for venta in ultimas_ventas %}
            <tr>
                <td>{{ venta.cliente }}</td>
                <td>RD$ {{ "%.2f"|format(venta.total) }}</td>
                <td>{{ nombres_pago[venta.forma_pago] }}</td>
            </tr>
            {% endfor %}
        </table>
        {% else %}
        <p class="vacio">Todavía no hay ventas.</p>
        {% endif %}
    </section>
</div>
</body>
</html>
"""

@app.route("/")
def inicio():
    inventario = db.session.scalars(select(Producto).order_by(Producto.nombre)).all()
    total_general = sum(p.cantidad * p.precio for p in inventario)

    return render_template_string(
        INVENTARIO_HTML,
        inventario=inventario,
        total_general=total_general,
    )

@app.route("/dashboard")
def dashboard():
    ahora = datetime.utcnow()

    inicio_hoy = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    inicio_manana = inicio_hoy + timedelta(days=1)
    inicio_mes = ahora.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    ventas_hoy = (
        db.session.scalar(
            select(db.func.coalesce(db.func.sum(Venta.total), 0)).where(
                Venta.creada >= inicio_hoy,
                Venta.creada < inicio_manana,
            )
        )
        or 0
    )

    ventas_mes = (
        db.session.scalar(
            select(db.func.coalesce(db.func.sum(Venta.total), 0)).where(
                Venta.creada >= inicio_mes,
            )
        )
        or 0
    )

    valor_inventario = (
        db.session.scalar(
            select(
                db.func.coalesce(
                    db.func.sum(Producto.cantidad * Producto.precio),
                    0,
                )
            )
        )
        or 0
    )

    total_pendiente = (
        db.session.scalar(
            select(db.func.coalesce(db.func.sum(Venta.total), 0)).where(
                Venta.forma_pago == "pendiente",
            )
        )
        or 0
    )

    productos_bajos = db.session.scalars(
        select(Producto)
        .where(Producto.cantidad <= 5)
        .order_by(Producto.cantidad, Producto.nombre)
        .limit(10)
    ).all()

    ultimas_ventas = db.session.scalars(
        select(Venta)
        .order_by(Venta.creada.desc(), Venta.id.desc())
        .limit(5)
    ).all()

    return render_template_string(
        DASHBOARD_HTML,
        ventas_hoy=ventas_hoy,
        ventas_mes=ventas_mes,
        valor_inventario=valor_inventario,
        total_pendiente=total_pendiente,
        productos_bajos=productos_bajos,
        ultimas_ventas=ultimas_ventas,
        nombres_pago={
            "efectivo": "Efectivo",
            "banco": "Banco",
            "pendiente": "Pendiente",
        },
    )

@app.route("/agregar", methods=["POST"])
def agregar():
    nombre = request.form.get("nombre", "").strip()

    if not nombre:
        abort(400, description="El nombre del producto es obligatorio.")

    db.session.add(
        Producto(
            nombre=nombre,
            cantidad=cantidad_formulario(),
            precio=dinero_formulario("precio"),
        )
    )
    db.session.commit()

    return redirect(url_for("inicio"))


@app.route("/eliminar/<int:producto_id>", methods=["POST"])
def eliminar(producto_id):
    producto = db.session.get(Producto, producto_id)

    if producto is not None:
        db.session.delete(producto)
        db.session.commit()

    return redirect(url_for("inicio"))


EDITAR_HTML = """
<!doctype html>
<html lang="es">
<head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta charset="utf-8">
<title>Editar producto</title>
<style>
body{font-family:Arial;background:#f4f6f9;padding:20px}
.card{background:white;padding:20px;border-radius:12px;max-width:500px;margin:30px auto}
input,button{box-sizing:border-box;padding:10px;margin:6px 0;width:100%;border:1px solid #ccc;border-radius:6px}
button{background:#27ae60;color:white;border:0}
</style>
</head>
<body>
<div class="card">
    <h2>✏️ Editar Producto</h2>
    <form method="post">
        <input name="nombre" value="{{ item.nombre }}" maxlength="160" required>
        <input name="cantidad" type="number" min="0" step="1" value="{{ item.cantidad }}" required>
        <input name="precio" type="number" min="0" step="0.01" value="{{ item.precio }}" required>
        <button type="submit">Guardar</button>
    </form>
    <a href="{{ url_for('inicio') }}">⬅ Volver</a>
</div>
</body>
</html>
"""


@app.route("/editar/<int:producto_id>", methods=["GET", "POST"])
def editar(producto_id):
    item = db.session.get(Producto, producto_id)

    if item is None:
        abort(404)

    if request.method == "POST":
        nombre = request.form.get("nombre", "").strip()

        if not nombre:
            abort(400, description="El nombre del producto es obligatorio.")

        item.nombre = nombre
        item.cantidad = cantidad_formulario()
        item.precio = dinero_formulario("precio")
        db.session.commit()

        return redirect(url_for("inicio"))

    return render_template_string(EDITAR_HTML, item=item)


FINANZAS_HTML = """
<!doctype html>
<html lang="es">
<head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta charset="utf-8">
<title>Finanzas</title>
<style>
body{font-family:Arial;background:#eef2f7;padding:20px}
.card{background:white;padding:15px;border-radius:12px;box-shadow:0 4px 10px #0001;margin:0 auto 20px;max-width:700px}
h1{text-align:center}
input,button{box-sizing:border-box;padding:10px;margin:5px;border-radius:6px;border:1px solid #ccc}
button{background:#27ae60;color:white;border:0}
.center{text-align:center}
.btn{color:#2c3e50}
</style>
</head>
<body>
<h1>💰 Finanzas</h1>
<div class="card">
    <h3>📦 Inventario: ${{ "%.2f"|format(valor_inventario) }}</h3>
    <h3>💵 Efectivo: ${{ "%.2f"|format(finanzas.efectivo) }}</h3>
    <h3>🏦 Banco: ${{ "%.2f"|format(finanzas.banco) }}</h3>
    <h2>💎 Capital Total: ${{ "%.2f"|format(capital_total) }}</h2>
</div>
<div class="card">
    <h3>✏️ Modificar saldos</h3>
    <form method="post">
        <label>Efectivo
            <input name="efectivo" type="number" min="0" step="0.01"
                   value="{{ finanzas.efectivo }}" required>
        </label><br>
        <label>Banco
            <input name="banco" type="number" min="0" step="0.01"
                   value="{{ finanzas.banco }}" required>
        </label><br>
        <button type="submit">Guardar</button>
    </form>
</div>
<div class="center">
    <a class="btn" href="{{ url_for('inicio') }}">⬅ Volver al Inventario</a>
    <a class="btn" href="{{ url_for('historial_ventas') }}">🧾 Ventas</a>
</div>
</body>
</html>
"""


@app.route("/finanzas", methods=["GET", "POST"])
def finanzas():
    datos = leer_finanzas()

    if request.method == "POST":
        datos.efectivo = dinero_formulario("efectivo")
        datos.banco = dinero_formulario("banco")
        db.session.commit()
        return redirect(url_for("finanzas"))

    valor_inventario = (
        db.session.scalar(select(db.func.sum(Producto.cantidad * Producto.precio))) or 0
    )
    capital_total = datos.efectivo + datos.banco + valor_inventario

    return render_template_string(
        FINANZAS_HTML,
        valor_inventario=valor_inventario,
        finanzas=datos,
        capital_total=capital_total,
    )


VENTA_NUEVA_HTML = """
<!doctype html>
<html lang="es">
<head>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta charset="utf-8">
<title>Nueva venta</title>
<style>
body{font-family:Arial,sans-serif;background:#f4f6f9;margin:0;padding:18px;color:#263238}
.card{background:white;padding:18px;border-radius:12px;box-shadow:0 4px 10px #0001;margin:0 auto 18px;max-width:850px}
h1{text-align:center;color:#2c3e50}
.row{display:flex;gap:8px;align-items:center;margin:8px 0}
.row select{flex:1}
.row input{width:90px}
input,select,button{box-sizing:border-box;padding:10px;border:1px solid #ccc;border-radius:6px;font-size:16px}
input,select{max-width:100%}
label{display:block;margin:12px 0 4px}
label input,label select{width:100%}
button,.btn{background:#2c3e50;color:white;border:0;border-radius:6px;padding:10px 13px;text-decoration:none;cursor:pointer}
.primary{background:#27ae60}
.remove{background:#b03a2e;padding:8px 10px}
.nav{text-align:center;margin:16px}
.note{background:#fff7df;padding:11px;border-radius:8px;font-size:14px}
@media(max-width:560px){.row{flex-wrap:wrap}.row select{min-width:60%}.row input{flex:1;width:auto}}
</style>
</head>
<body>
<h1>🛒 Nueva venta</h1>
<div class="card">
<form method="post" action="{{ url_for('crear_venta') }}">
    <label>Nombre del cliente
        <input name="cliente" maxlength="160" required>
    </label>
    <label>Teléfono (opcional)
        <input name="telefono" maxlength="60">
    </label>
    <h3>Productos</h3>
    <div id="lineas">
        {% for i in range(1) %}
        <div class="row">
            <select name="producto_id" required>
                <option value="">Selecciona un producto</option>
                {% for p in productos %}
                <option value="{{ p.id }}">{{ p.nombre }} — {{ p.cantidad }} disponibles — RD$ {{ "%.2f"|format(p.precio) }}</option>
                {% endfor %}
            </select>
            <input name="cantidad" type="number" min="1" step="1" value="1"
                   required aria-label="Cantidad">
            <button type="button" class="remove"
                    onclick="this.parentElement.remove()">Quitar</button>
        </div>
        {% endfor %}
    </div>
    <button type="button" onclick="agregarLinea()">➕ Agregar otro producto</button>
    <label>Forma de pago
        <select name="forma_pago" required>
            <option value="efectivo">Efectivo</option>
            <option value="banco">Transferencia / banco</option>
            <option value="pendiente">Pendiente de pago</option>
        </select>
    </label>
    <p class="note">Este documento es un comprobante comercial sencillo; no incluye NCF ni es una factura fiscal.</p>
    <button class="primary" type="submit">Registrar venta y generar comprobante PDF</button>
</form>
</div>
<div class="nav">
    <a class="btn" href="{{ url_for('inicio') }}">⬅ Inventario</a>
    <a class="btn" href="{{ url_for('historial_ventas') }}">Ver ventas</a>
</div>
<template id="plantilla-linea">
    <div class="row">
        <select name="producto_id" required>
            <option value="">Selecciona un producto</option>
            {% for p in productos %}
            <option value="{{ p.id }}">{{ p.nombre }} — {{ p.cantidad }} disponibles — RD$ {{ "%.2f"|format(p.precio) }}</option>
            {% endfor %}
        </select>
        <input name="cantidad" type="number" min="1" step="1" value="1"
               required aria-label="Cantidad">
        <button type="button" class="remove"
                onclick="this.parentElement.remove()">Quitar</button>
    </div>
</template>
<script>
function agregarLinea() {
    document.getElementById("lineas").appendChild(
        document.getElementById("plantilla-linea").content.cloneNode(true)
    );
}
</script>
</body>
</html>
"""


@app.route("/ventas/nueva")
def nueva_venta():
    productos = db.session.scalars(
        select(Producto)
        .where(Producto.cantidad > 0)
        .order_by(Producto.nombre)
    ).all()

    return render_template_string(VENTA_NUEVA_HTML, productos=productos)


@app.route("/ventas/crear", methods=["POST"])
def crear_venta():
    cliente = request.form.get("cliente", "").strip()
    telefono = request.form.get("telefono", "").strip()
    forma_pago = request.form.get("forma_pago", "")

    if not cliente:
        abort(400, description="Escribe el nombre del cliente.")

    if forma_pago not in {"efectivo", "banco", "pendiente"}:
        abort(400, description="Selecciona una forma de pago válida.")

    ids = request.form.getlist("producto_id")
    cantidades = request.form.getlist("cantidad")

    if not ids or len(ids) != len(cantidades):
        abort(400, description="Agrega al menos un producto a la venta.")

    carrito = {}

    try:
        for producto_id, cantidad in zip(ids, cantidades):
            if not producto_id:
                continue

            pid, qty = int(producto_id), int(cantidad)

            if qty < 1:
                raise ValueError

            carrito[pid] = carrito.get(pid, 0) + qty

    except ValueError:
        abort(400, description="Revisa los productos y las cantidades.")

    if not carrito:
        abort(400, description="Agrega al menos un producto a la venta.")

    lineas = []
    total = 0.0

    for producto_id, cantidad in carrito.items():
        producto = db.session.get(Producto, producto_id)

        if producto is None:
            abort(400, description="Uno de los productos ya no existe.")

        if cantidad > producto.cantidad:
            abort(
                400,
                description=f"Solo hay {producto.cantidad} unidades de {producto.nombre}.",
            )

        subtotal = round(cantidad * producto.precio, 2)
        total += subtotal
        lineas.append((producto, cantidad, subtotal))

    total = round(total, 2)

    venta = Venta(
        cliente=cliente,
        telefono=telefono or None,
        forma_pago=forma_pago,
        total=total,
    )
    db.session.add(venta)

    try:
        db.session.flush()

        for producto, cantidad, subtotal in lineas:
            producto.cantidad -= cantidad
            db.session.add(
                DetalleVenta(
                    venta_id=venta.id,
                    producto_id=producto.id,
                    producto_nombre=producto.nombre,
                    cantidad=cantidad,
                    precio_unitario=producto.precio,
                    subtotal=subtotal,
                )
            )

        finanzas = leer_finanzas()

        if forma_pago == "efectivo":
            finanzas.efectivo += total
        elif forma_pago == "banco":
            finanzas.banco += total

        db.session.commit()

    except Exception:
        db.session.rollback()
        raise

    return redirect(url_for("comprobante_venta", venta_id=venta.id))


@app.route("/ventas")
def historial_ventas():
    ventas = db.session.scalars(
        select(Venta).order_by(Venta.creada.desc(), Venta.id.desc())
    ).all()

    return render_template_string(
        """
        <!doctype html>
        <html lang="es">
        <head>
            <meta name="viewport" content="width=device-width, initial-scale=1">
            <meta charset="utf-8">
            <title>Ventas</title>
            <style>
                body{font-family:Arial;background:#f4f6f9;padding:18px;color:#263238}
                .card{background:white;padding:16px;border-radius:12px;max-width:900px;margin:0 auto 18px;overflow-x:auto}
                h1{text-align:center}
                table{width:100%;border-collapse:collapse;min-width:560px}
                th,td{padding:10px;text-align:left;border-bottom:1px solid #ddd}
                th{background:#2c3e50;color:white}
                .btn{display:inline-block;background:#2c3e50;color:white;padding:9px 12px;border-radius:6px;text-decoration:none}
                .center{text-align:center}
            </style>
        </head>
        <body>
            <h1>🧾 Historial de ventas</h1>
            <div class="card">
                <table>
                    <tr>
                        <th>Comprobante</th><th>Fecha</th><th>Cliente</th>
                        <th>Total</th><th>Pago</th><th>PDF</th>
                    </tr>
                    {% for v in ventas %}
                    <tr>
                        <td>V-{{ "%06d"|format(v.id) }}</td>
                        <td>{{ v.creada.strftime("%d/%m/%Y %I:%M %p") }}</td>
                        <td>{{ v.cliente }}</td>
                        <td>RD$ {{ "%.2f"|format(v.total) }}</td>
                        <td>{{ nombres_pago[v.forma_pago] }}</td>
                        <td>
                            <a href="{{ url_for('comprobante_venta', venta_id=v.id) }}">
                                Descargar
                            </a>
                        </td>
                    </tr>
                    {% else %}
                    <tr><td colspan="6">Todavía no hay ventas.</td></tr>
                    {% endfor %}
                </table>
            </div>
            <div class="center">
                <a class="btn" href="{{ url_for('inicio') }}">⬅ Inventario</a>
                <a class="btn" href="{{ url_for('nueva_venta') }}">➕ Nueva venta</a>
            </div>
        </body>
        </html>
        """,
        ventas=ventas,
        nombres_pago={
            "efectivo": "Efectivo",
            "banco": "Transferencia / banco",
            "pendiente": "Pendiente",
        },
    )


@app.route("/ventas/<int:venta_id>/comprobante.pdf")
def comprobante_venta(venta_id):
    venta = db.session.get(Venta, venta_id)

    if venta is None:
        abort(404)

    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=LETTER,
        rightMargin=0.65 * inch,
        leftMargin=0.65 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
    )

    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="ReceiptTitle",
            parent=styles["Title"],
            alignment=TA_CENTER,
            textColor=colors.HexColor("#2c3e50"),
        )
    )
    styles.add(
        ParagraphStyle(
            name="ReceiptRight",
            parent=styles["Normal"],
            alignment=TA_RIGHT,
        )
    )

    negocio = escape(os.environ.get("NOMBRE_NEGOCIO", "Inventario Pro - Julio"))
    telefono_negocio = escape(os.environ.get("TELEFONO_NEGOCIO", ""))

    elementos = [
        Paragraph(negocio, styles["ReceiptTitle"]),
        Paragraph("COMPROBANTE DE VENTA", styles["Heading2"]),
        Spacer(1, 8),
    ]

    elementos.append(
        Paragraph(
            f"<b>Comprobante:</b> V-{venta.id:06d} &nbsp;&nbsp; "
            f"<b>Fecha:</b> {venta.creada.strftime('%d/%m/%Y %I:%M %p')}",
            styles["Normal"],
        )
    )
    elementos.append(
        Paragraph(f"<b>Cliente:</b> {escape(venta.cliente)}", styles["Normal"])
    )

    if venta.telefono:
        elementos.append(
            Paragraph(f"<b>Teléfono:</b> {escape(venta.telefono)}", styles["Normal"])
        )

    if telefono_negocio:
        elementos.append(
            Paragraph(f"<b>Contacto:</b> {telefono_negocio}", styles["Normal"])
        )

    elementos.append(Spacer(1, 14))

    filas = [["Producto", "Cant.", "Precio", "Importe"]]

    for detalle in venta.detalles:
        filas.append(
            [
                Paragraph(escape(detalle.producto_nombre), styles["Normal"]),
                str(detalle.cantidad),
                f"RD$ {detalle.precio_unitario:,.2f}",
                f"RD$ {detalle.subtotal:,.2f}",
            ]
        )

    tabla = Table(
        filas,
        colWidths=[3.35 * inch, 0.65 * inch, 1.15 * inch, 1.25 * inch],
        repeatRows=1,
    )
    tabla.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2c3e50")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d5d8dc")),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#f4f6f9")],
                ),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )

    elementos.extend([tabla, Spacer(1, 12)])

    nombres_pago = {
        "efectivo": "Efectivo",
        "banco": "Transferencia / banco",
        "pendiente": "Pendiente de pago",
    }

    elementos.append(
        Paragraph(f"<b>Total:</b> RD$ {venta.total:,.2f}", styles["Heading2"])
    )
    elementos.append(
        Paragraph(
            f"<b>Forma de pago:</b> {nombres_pago[venta.forma_pago]}",
            styles["Normal"],
        )
    )
    elementos.append(Spacer(1, 22))
    elementos.append(
        Paragraph(
            "Comprobante comercial sencillo. No incluye NCF y no es un comprobante fiscal.",
            styles["Italic"],
        )
    )
    elementos.append(Spacer(1, 10))
    elementos.append(Paragraph("Gracias por su compra.", styles["ReceiptRight"]))

    doc.build(elementos)
    output.seek(0)

    return send_file(
        output,
        mimetype="application/pdf",
        as_attachment=True,
        download_name=f"comprobante_V-{venta.id:06d}.pdf",
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)