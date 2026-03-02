from flask import Flask, render_template_string, request, redirect
import json, os

app = Flask(__name__)
ARCHIVO = "inventario.json"
ARCHIVO_FINANZAS = "finanzas.json"


# ----------------- FUNCIONES -----------------

def cargar_inventario():
    if not os.path.exists(ARCHIVO):
        return []
    try:
        with open(ARCHIVO, "r") as f:
            return json.load(f)
    except:
        return []
    
def guardar_inventario(data):
    with open(ARCHIVO, "w") as f:
        json.dump(data, f, indent=4)

def cargar_finanzas():
    if not os.path.exists(ARCHIVO_FINANZAS):
        return {"efectivo": 0, "banco": 0}
    try:
        with open(ARCHIVO_FINANZAS, "r") as f:
            return json.load(f)
    except:
        return {"efectivo": 0, "banco": 0}

def guardar_finanzas(data):
    with open(ARCHIVO_FINANZAS, "w") as f:
        json.dump(data, f, indent=4)


# ----------------- INVENTARIO -----------------

@app.route("/")
def inicio():
    inventario = cargar_inventario()
    total_general = sum(p["cantidad"] * p["precio"] for p in inventario)

    html = """
<!DOCTYPE html>
<html>
<head>
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Inventario Pro</title>

<style>
body {
    font-family: Arial, sans-serif;
    background: #f4f6f9;
    margin: 0;
    padding: 20px;
}
h1 {
    text-align: center;
    color: #2c3e50;
}
.card {
    background: white;
    padding: 15px;
    border-radius: 12px;
    box-shadow: 0 4px 10px rgba(0,0,0,0.08);
    margin-bottom: 20px;
}
.btn {
    background: #2c3e50;
    color: white;
    padding: 6px 12px;
    text-decoration: none;
    border-radius: 6px;
    font-size: 14px;
}
.btn:hover {
    background: #34495e;
}
table {
    width: 100%;
    border-collapse: collapse;
}
th {
    background: #2c3e50;
    color: white;
    padding: 10px;
}
td {
    padding: 8px;
    text-align: center;
}
tr:nth-child(even) {
    background: #f2f2f2;
}
input {
    padding: 6px;
    margin: 4px;
    border-radius: 6px;
    border: 1px solid #ccc;
}
button {
    background: #27ae60;
    color: white;
    padding: 6px 12px;
    border: none;
    border-radius: 6px;
}
button:hover {
    background: #2ecc71;
}
</style>
</head>

<body>

<h1>📦 Inventario Pro - Julio</h1>

<div style="text-align:center; margin-bottom:20px;">
    <a class="btn" href="/finanzas">💰 Finanzas</a>
</div>

<div class="card">
    <h3>Total General: ${{ "%.2f"|format(total_general) }}</h3>
</div>

<div class="card">
<table>
<tr>
<th>Nombre</th>
<th>Cantidad</th>
<th>Precio</th>
<th>Total</th>
<th>Acciones</th>
</tr>

{% for item in inventario %}
<tr>
<td>{{ item.nombre }}</td>
<td>{{ item.cantidad }}</td>
<td>${{ "%.2f"|format(item.precio) }}</td>
<td>${{ "%.2f"|format(item.cantidad * item.precio) }}</td>
<td>
<a class="btn" href="/editar/{{ loop.index0 }}">✏</a>
<a class="btn" href="/eliminar/{{ loop.index0 }}">❌</a>
</td>
</tr>
{% endfor %}

</table>
</div>

<div class="card">
<h3>➕ Agregar Producto</h3>
<form method="POST" action="/agregar">
<input name="nombre" placeholder="Nombre" required>
<input name="cantidad" type="number" placeholder="Cantidad" required>
<input name="precio" type="number" step="0.01" placeholder="Precio" required>
<button type="submit">Agregar</button>
</form>
</div>

</body>
</html>
"""
    return render_template_string(html, inventario=inventario, total_general=total_general)


@app.route("/agregar", methods=["POST"])
def agregar():
    inventario = cargar_inventario()

    nuevo = {
        "nombre": request.form["nombre"],
        "cantidad": int(request.form["cantidad"]),
        "precio": float(request.form["precio"])
    }

    inventario.append(nuevo)
    guardar_inventario(inventario)
    return redirect("/")


@app.route("/eliminar/<int:index>")
def eliminar(index):
    inventario = cargar_inventario()
    if 0 <= index < len(inventario):
        inventario.pop(index)
        guardar_inventario(inventario)
    return redirect("/")


@app.route("/editar/<int:index>", methods=["GET", "POST"])
def editar(index):
    inventario = cargar_inventario()

    if request.method == "POST":
        inventario[index]["nombre"] = request.form["nombre"]
        inventario[index]["cantidad"] = int(request.form["cantidad"])
        inventario[index]["precio"] = float(request.form["precio"])
        guardar_inventario(inventario)
        return redirect("/")

    item = inventario[index]

    html = """
    <h2 style="text-align:center;">✏ Editar Producto</h2>
    <form method="POST" style="text-align:center;">
        <input name="nombre" value="{{ item.nombre }}" required>
        <input name="cantidad" type="number" value="{{ item.cantidad }}" required>
        <input name="precio" type="number" step="0.01" value="{{ item.precio }}" required>
        <button type="submit">Guardar</button>
    </form>
    <div style="text-align:center; margin-top:15px;">
        <a href="/">⬅ Volver</a>
    </div>
    """
    return render_template_string(html, item=item)


# ----------------- FINANZAS -----------------

@app.route("/finanzas", methods=["GET", "POST"])
def finanzas():
    inventario = cargar_inventario()
    finanzas = cargar_finanzas()

    if request.method == "POST":
        finanzas["efectivo"] = float(request.form["efectivo"])
        finanzas["banco"] = float(request.form["banco"])
        guardar_finanzas(finanzas)
        return redirect("/finanzas")

    valor_inventario = sum(p["cantidad"] * p["precio"] for p in inventario)
    capital_total = finanzas["efectivo"] + finanzas["banco"] + valor_inventario

    html = """
<!DOCTYPE html>
<html>
<head>
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Finanzas</title>
<style>
body {
    font-family: Arial, sans-serif;
    background: #eef2f7;
    padding: 20px;
}
.card {
    background: white;
    padding: 15px;
    border-radius: 12px;
    box-shadow: 0 4px 10px rgba(0,0,0,0.08);
    margin-bottom: 20px;
}
h1 { text-align:center; }
input {
    padding: 6px;
    margin: 5px;
    border-radius: 6px;
    border: 1px solid #ccc;
}
button {
    background: #27ae60;
    color: white;
    padding: 6px 12px;
    border: none;
    border-radius: 6px;
}
button:hover { background: #2ecc71; }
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
<h3>✏ Modificar</h3>
<form method="POST">
<input name="efectivo" type="number" step="0.01" value="{{ finanzas.efectivo }}" required>
<input name="banco" type="number" step="0.01" value="{{ finanzas.banco }}" required>
<button type="submit">Guardar</button>
</form>
</div>

<div style="text-align:center;">
<a href="/">⬅ Volver al Inventario</a>
</div>

</body>
</html>
"""
    return render_template_string(html,
                                  valor_inventario=valor_inventario,
                                  finanzas=finanzas,
                                  capital_total=capital_total)


import os

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)