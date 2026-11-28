import json
import os
from pathlib import Path

from flask import Flask, abort, redirect, render_template_string, request, url_for
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import select

app = Flask(__name__)

# Render provides DATABASE_URL. SQLite is a convenient local fallback.
database_url = os.environ.get("DATABASE_URL", "sqlite:///inventario.db")
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)


class Producto(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(160), nullable=False)
    cantidad = db.Column(db.Integer, nullable=False, default=0)
    precio = db.Column(db.Float, nullable=False, default=0)


class Finanzas(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    efectivo = db.Column(db.Float, nullable=False, default=0)
    banco = db.Column(db.Float, nullable=False, default=0)


def importar_json_si_base_vacia():
    """Importa inventario.json y finanzas.json una sola vez, si existen."""
    if db.session.scalar(select(db.func.count()).select_from(Producto)) == 0:
        ruta = Path("inventario.json")
        if ruta.is_file():
            try:
                productos = json.loads(ruta.read_text(encoding="utf-8"))
                for item in productos:
                    db.session.add(Producto(
                        nombre=str(item["nombre"]).strip(),
                        cantidad=int(item["cantidad"]),
                        precio=float(item["precio"]),
                    ))
            except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
                app.logger.exception("No se pudo importar inventario.json")

    if db.session.get(Finanzas, 1) is None:
        ruta = Path("finanzas.json")
        datos = {"efectivo": 0, "banco": 0}
        if ruta.is_file():
            try:
                datos.update(json.loads(ruta.read_text(encoding="utf-8")))
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                app.logger.exception("No se pudo importar finanzas.json")
        db.session.add(Finanzas(id=1, efectivo=float(datos["efectivo"]), banco=float(datos["banco"])))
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
        abort(400, description=f"El valor de {campo} debe ser un número igual o mayor que cero.")


def cantidad_formulario():
    try:
        valor = int(request.form["cantidad"])
        if valor < 0:
            raise ValueError
        return valor
    except (KeyError, ValueError):
        abort(400, description="La cantidad debe ser un número entero igual o mayor que cero.")


INVENTARIO_HTML = """
<!doctype html><html lang="es"><head>
<meta name="viewport" content="width=device-width, initial-scale=1"><meta charset="utf-8">
<title>Inventario Pro</title>
<style>
body{font-family:Arial,sans-serif;background:#f4f6f9;margin:0;padding:20px;color:#263238}
h1{text-align:center;color:#2c3e50}.card{background:white;padding:15px;border-radius:12px;box-shadow:0 4px 10px #0001;margin:0 auto 20px;max-width:1000px;overflow-x:auto}
.btn,button{display:inline-block;background:#2c3e50;color:white;padding:8px 12px;text-decoration:none;border:0;border-radius:6px;font-size:14px;cursor:pointer}
button{background:#27ae60}.danger{background:#b03a2e}table{width:100%;border-collapse:collapse;min-width:600px}th{background:#2c3e50;color:white;padding:10px}td{padding:8px;text-align:center}tr:nth-child(even){background:#f2f2f2}
input{box-sizing:border-box;padding:9px;margin:4px;border-radius:6px;border:1px solid #ccc}form.add{display:flex;flex-wrap:wrap;gap:4px}form.add input{flex:1;min-width:130px}.actions{display:flex;justify-content:center;gap:5px}.center{text-align:center}
</style></head><body>
<h1>📦 Inventario Pro - Julio</h1>
<div class="center" style="margin-bottom:20px"><a class="btn" href="{{ url_for('finanzas') }}">💰 Finanzas</a></div>
<div class="card"><h3>Total General: ${{ "%.2f"|format(total_general) }}</h3></div>
<div class="card"><table><tr><th>Nombre</th><th>Cantidad</th><th>Precio</th><th>Total</th><th>Acciones</th></tr>
{% for item in inventario %}<tr><td>{{ item.nombre }}</td><td>{{ item.cantidad }}</td><td>${{ "%.2f"|format(item.precio) }}</td><td>${{ "%.2f"|format(item.cantidad * item.precio) }}</td><td>
<div class="actions"><a class="btn" href="{{ url_for('editar', producto_id=item.id) }}">✏️</a>
<form method="post" action="{{ url_for('eliminar', producto_id=item.id) }}" onsubmit="return confirm('¿Eliminar este producto?')"><button class="danger" type="submit">❌</button></form></div></td></tr>
{% else %}<tr><td colspan="5">Todavía no hay productos.</td></tr>{% endfor %}</table></div>
<div class="card"><h3>➕ Agregar Producto</h3><form class="add" method="post" action="{{ url_for('agregar') }}">
<input name="nombre" placeholder="Nombre" maxlength="160" required><input name="cantidad" type="number" min="0" step="1" placeholder="Cantidad" required>
<input name="precio" type="number" min="0" step="0.01" placeholder="Precio" required><button type="submit">Agregar</button></form></div>
</body></html>
"""


@app.route("/")
def inicio():
    inventario = db.session.scalars(select(Producto).order_by(Producto.nombre)).all()
    total_general = sum(p.cantidad * p.precio for p in inventario)
    return render_template_string(INVENTARIO_HTML, inventario=inventario, total_general=total_general)


@app.route("/agregar", methods=["POST"])
def agregar():
    nombre = request.form.get("nombre", "").strip()
    if not nombre:
        abort(400, description="El nombre del producto es obligatorio.")
    db.session.add(Producto(nombre=nombre, cantidad=cantidad_formulario(), precio=dinero_formulario("precio")))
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
<!doctype html><html lang="es"><head><meta name="viewport" content="width=device-width, initial-scale=1"><meta charset="utf-8"><title>Editar producto</title>
<style>body{font-family:Arial;background:#f4f6f9;padding:20px}.card{background:white;padding:20px;border-radius:12px;max-width:500px;margin:30px auto}input,button{box-sizing:border-box;padding:10px;margin:6px 0;width:100%;border:1px solid #ccc;border-radius:6px}button{background:#27ae60;color:white;border:0}</style></head><body>
<div class="card"><h2>✏️ Editar Producto</h2><form method="post"><input name="nombre" value="{{ item.nombre }}" maxlength="160" required>
<input name="cantidad" type="number" min="0" step="1" value="{{ item.cantidad }}" required><input name="precio" type="number" min="0" step="0.01" value="{{ item.precio }}" required>
<button type="submit">Guardar</button></form><a href="{{ url_for('inicio') }}">⬅ Volver</a></div></body></html>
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
<!doctype html><html lang="es"><head><meta name="viewport" content="width=device-width, initial-scale=1"><meta charset="utf-8"><title>Finanzas</title>
<style>body{font-family:Arial;background:#eef2f7;padding:20px}.card{background:white;padding:15px;border-radius:12px;box-shadow:0 4px 10px #0001;margin:0 auto 20px;max-width:700px}h1{text-align:center}input,button{box-sizing:border-box;padding:10px;margin:5px;border-radius:6px;border:1px solid #ccc}button{background:#27ae60;color:white;border:0}.center{text-align:center}.btn{color:#2c3e50}</style></head><body>
<h1>💰 Finanzas</h1><div class="card"><h3>📦 Inventario: ${{ "%.2f"|format(valor_inventario) }}</h3><h3>💵 Efectivo: ${{ "%.2f"|format(finanzas.efectivo) }}</h3><h3>🏦 Banco: ${{ "%.2f"|format(finanzas.banco) }}</h3><h2>💎 Capital Total: ${{ "%.2f"|format(capital_total) }}</h2></div>
<div class="card"><h3>✏️ Modificar saldos</h3><form method="post"><label>Efectivo <input name="efectivo" type="number" min="0" step="0.01" value="{{ finanzas.efectivo }}" required></label><br>
<label>Banco <input name="banco" type="number" min="0" step="0.01" value="{{ finanzas.banco }}" required></label><br><button type="submit">Guardar</button></form></div>
<div class="center"><a class="btn" href="{{ url_for('inicio') }}">⬅ Volver al Inventario</a></div></body></html>
"""


@app.route("/finanzas", methods=["GET", "POST"])
def finanzas():
    datos = leer_finanzas()
    if request.method == "POST":
        datos.efectivo = dinero_formulario("efectivo")
        datos.banco = dinero_formulario("banco")
        db.session.commit()
        return redirect(url_for("finanzas"))
    valor_inventario = db.session.scalar(select(db.func.sum(Producto.cantidad * Producto.precio))) or 0
    capital_total = datos.efectivo + datos.banco + valor_inventario
    return render_template_string(FINANZAS_HTML, valor_inventario=valor_inventario, finanzas=datos, capital_total=capital_total)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
