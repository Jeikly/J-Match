from pathlib import Path
import json
import os
import sqlite3
from flask import Flask, abort, flash, jsonify, redirect, render_template, request, url_for

import datos_iniciales
from recomendador import interpretar, pesos, recomendar

BASE = Path(__file__).resolve().parent
DB = Path(os.environ.get('JMATCH_DB', BASE / 'jmatch.db'))
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'solo-desarrollo-local-cambiar-antes-de-publicar')
app.jinja_env.filters['pesos'] = pesos

EJEMPLOS = [
    'Quiero contestar llamadas y ver mis mensajes de WhatsApp. Tengo la muñeca delgada y mi presupuesto es de 150 mil.',
    'Busco uno para responder WhatsApp con notas de voz y ver mapas, que no pase de 200.000.',
    'Para correr, medir el ritmo cardíaco y que sea sumergible para nadar, hasta 130 mil.',
    'Un reloj para mi hijo que no tiene celular: quiero saber dónde está y que me pueda llamar.',
]


def connection():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize():
    """Crea las tablas, migra bases del Corte I y carga el catálogo inicial."""
    with connection() as db:
        columnas = {r['name'] for r in db.execute('PRAGMA table_info(caracteristicas)')}
        if columnas and 'palabras_clave' not in columnas:        # base creada en el Corte I
            db.execute('ALTER TABLE caracteristicas ADD COLUMN palabras_clave TEXT')
        db.executescript((BASE / 'schema.sql').read_text(encoding='utf-8'))
        sembrar(db)


def sembrar(db):
    db.executemany('INSERT OR IGNORE INTO categorias (nombre, descripcion) VALUES (?,?)',
                   datos_iniciales.CATEGORIAS)
    for nombre, descripcion, claves in datos_iniciales.CARACTERISTICAS:
        db.execute('INSERT OR IGNORE INTO caracteristicas (nombre, descripcion, palabras_clave) VALUES (?,?,?)',
                   (nombre, descripcion, claves))
        db.execute("UPDATE caracteristicas SET palabras_clave=? WHERE nombre=? AND IFNULL(palabras_clave,'')=''",
                   (claves, nombre))
    if db.execute('SELECT COUNT(*) FROM smartwatches').fetchone()[0]:
        return                                                  # no se pisa un catálogo existente
    cat = {r['nombre']: r['id_categoria'] for r in db.execute('SELECT * FROM categorias')}
    feat = {r['nombre']: r['id_caracteristica'] for r in db.execute('SELECT * FROM caracteristicas')}
    for w in datos_iniciales.SMARTWATCHES:
        cur = db.execute('''INSERT INTO smartwatches (id_categoria,nombre,modelo,precio,tamano_mm,
                            tipo_pantalla,compatibilidad,descripcion) VALUES (?,?,?,?,?,?,?,?)''',
                         (cat[w['categoria']], w['nombre'], w['modelo'], w['precio'], w['tamano_mm'],
                          w['tipo_pantalla'], w['compatibilidad'], w['descripcion']))
        db.executemany('INSERT INTO smartwatch_caracteristicas VALUES (?,?)',
                       [(cur.lastrowid, feat[f]) for f in w['funciones']])
    db.commit()


def options(db):
    categories = db.execute('SELECT * FROM categorias ORDER BY nombre').fetchall()
    features = db.execute('SELECT * FROM caracteristicas ORDER BY nombre').fetchall()
    return categories, features


def catalogo_para_recomendar(db):
    """Catálogo verificado en el formato que espera el recomendador."""
    relojes = [dict(r) for r in db.execute('''SELECT s.*, c.nombre AS categoria FROM smartwatches s
                                             JOIN categorias c ON c.id_categoria=s.id_categoria''')]
    funciones = {}
    for r in db.execute('''SELECT sc.id_smartwatch, f.nombre FROM smartwatch_caracteristicas sc
                           JOIN caracteristicas f ON f.id_caracteristica=sc.id_caracteristica'''):
        funciones.setdefault(r['id_smartwatch'], []).append(r['nombre'])
    for w in relojes:
        w['funciones'] = funciones.get(w['id_smartwatch'], [])
    caracteristicas = [dict(r) for r in db.execute('SELECT nombre, palabras_clave FROM caracteristicas')]
    return relojes, caracteristicas


def resolver_consulta(db, texto):
    """RF-07 a RF-10: interpreta, recomienda y guarda la consulta. Devuelve su id."""
    relojes, caracteristicas = catalogo_para_recomendar(db)
    perfil = interpretar(texto, caracteristicas)
    resultados = recomendar(perfil, relojes)
    resumen = perfil.resumen()
    cur = db.execute('''INSERT INTO consultas (texto, presupuesto_min, presupuesto_max, tamano_preferido,
                        compatibilidad, funciones_detectadas) VALUES (?,?,?,?,?,?)''',
                     (texto, perfil.presupuesto_min, perfil.presupuesto_max, resumen['tamano'],
                      resumen['compatibilidad'],
                      json.dumps({'funciones': perfil.funciones, 'excluidas': perfil.excluidas,
                                  'presupuesto': resumen['presupuesto'], 'para_ninos': perfil.para_ninos},
                                 ensure_ascii=False)))
    db.executemany('INSERT INTO recomendaciones VALUES (?,?,?,?,?)',
                   [(cur.lastrowid, r['reloj']['id_smartwatch'], r['posicion'], r['puntaje'],
                     json.dumps({'lineas': r['explicacion'], 'cumple': r['cumple'], 'faltan': r['faltan']},
                                ensure_ascii=False)) for r in resultados])
    db.commit()
    return cur.lastrowid, perfil, resultados


# ------------------------------------------------------------ asistente
@app.route('/', methods=['GET', 'POST'])
def asistente():
    if request.method == 'POST':
        texto = request.form.get('texto', '').strip()
        if len(texto) < 5:
            flash('Cuéntame qué buscas en tu reloj (al menos unas palabras).', 'error')
        elif len(texto) > 600:
            flash('La descripción es muy larga; resúmela en máximo 600 caracteres.', 'error')
        else:
            with connection() as db:
                id_consulta, _, _ = resolver_consulta(db, texto)
            return redirect(url_for('ver_consulta', id_consulta=id_consulta))
    with connection() as db:
        total = db.execute('SELECT COUNT(*) FROM smartwatches').fetchone()[0]
    return render_template('asistente.html', ejemplos=EJEMPLOS, total=total)


@app.route('/consulta/<int:id_consulta>')
def ver_consulta(id_consulta):
    with connection() as db:
        consulta = db.execute('SELECT * FROM consultas WHERE id_consulta=?', (id_consulta,)).fetchone()
        if consulta is None:
            abort(404)
        filas = db.execute('''SELECT r.*, s.nombre, s.modelo, s.precio, s.tamano_mm, s.tipo_pantalla,
                              s.compatibilidad, c.nombre AS categoria
                              FROM recomendaciones r JOIN smartwatches s ON s.id_smartwatch=r.id_smartwatch
                              JOIN categorias c ON c.id_categoria=s.id_categoria
                              WHERE r.id_consulta=? ORDER BY r.posicion''', (id_consulta,)).fetchall()
    perfil = json.loads(consulta['funciones_detectadas'] or '{}')
    recs = [dict(f, **json.loads(f['explicacion'] or '{}')) for f in filas]
    return render_template('consulta.html', consulta=consulta, perfil=perfil, recs=recs)


@app.route('/historial')
def historial():
    with connection() as db:
        filas = db.execute('''SELECT q.*, s.nombre AS mejor, r.puntaje,
                              (SELECT COUNT(*) FROM recomendaciones x WHERE x.id_consulta=q.id_consulta) AS n
                              FROM consultas q
                              LEFT JOIN recomendaciones r ON r.id_consulta=q.id_consulta AND r.posicion=1
                              LEFT JOIN smartwatches s ON s.id_smartwatch=r.id_smartwatch
                              ORDER BY q.id_consulta DESC''').fetchall()
    items = [dict(f, funciones=[x['nombre'] for x in json.loads(f['funciones_detectadas'] or '{}').get('funciones', [])])
             for f in filas]
    return render_template('historial.html', items=items)


@app.route('/api/recomendar', methods=['POST'])
def api_recomendar():
    """Endpoint JSON para probar el asistente desde Postman u otra aplicación."""
    datos = request.get_json(silent=True) or {}
    texto = str(datos.get('texto', '')).strip()
    if not 5 <= len(texto) <= 600:
        return jsonify(error='Envía un campo "texto" de 5 a 600 caracteres.'), 400
    with connection() as db:
        id_consulta, perfil, resultados = resolver_consulta(db, texto)
    return jsonify(id_consulta=id_consulta, entendido=perfil.resumen(), recomendaciones=[
        {'posicion': r['posicion'], 'puntaje': r['puntaje'], 'nombre': r['reloj']['nombre'],
         'precio': r['reloj']['precio'], 'cumple': r['cumple'], 'faltan': r['faltan'],
         'explicacion': r['explicacion']} for r in resultados])


# ------------------------------------------------------------ catálogo (CRUD, Corte I)
def validate(form, db):
    errors = []
    nombre = form.get('nombre', '').strip()
    modelo = form.get('modelo', '').strip()
    if not nombre or not modelo:
        errors.append('Nombre y modelo son obligatorios.')
    try:
        precio = int(form.get('precio', ''))
        if precio < 0: raise ValueError()
    except ValueError:
        precio = 0
        errors.append('El precio debe ser un entero mayor o igual a cero (COP).')
    raw_size = form.get('tamano_mm', '').strip()
    try:
        tamano = int(raw_size) if raw_size else None
        if tamano is not None and tamano <= 0: raise ValueError()
    except ValueError:
        tamano = None
        errors.append('El tamaño debe ser un número entero positivo.')
    try:
        categoria = int(form.get('id_categoria', ''))
        if not db.execute('SELECT 1 FROM categorias WHERE id_categoria=?', (categoria,)).fetchone():
            raise ValueError()
    except ValueError:
        categoria = None
        errors.append('Selecciona una categoría válida.')
    selected = set()
    for raw in form.getlist('caracteristicas'):
        try: selected.add(int(raw))
        except ValueError: errors.append('Característica no válida.')
    valid = {r['id_caracteristica'] for r in db.execute('SELECT id_caracteristica FROM caracteristicas')}
    if not selected.issubset(valid): errors.append('Una característica seleccionada no existe.')
    data = (categoria, nombre, modelo, precio, tamano,
            form.get('tipo_pantalla', '').strip(),
            form.get('compatibilidad', '').strip(),
            form.get('descripcion', '').strip())
    return data, selected, errors


@app.route('/catalogo')
def catalogo():
    with connection() as db:
        rows = db.execute('''SELECT s.*, c.nombre AS categoria,
            (SELECT GROUP_CONCAT(f.nombre, ', ') FROM smartwatch_caracteristicas sc
             JOIN caracteristicas f ON f.id_caracteristica=sc.id_caracteristica
             WHERE sc.id_smartwatch=s.id_smartwatch) AS funciones
            FROM smartwatches s JOIN categorias c ON c.id_categoria=s.id_categoria
            ORDER BY s.id_smartwatch DESC''').fetchall()
    return render_template('index.html', items=rows)


@app.route('/nuevo', methods=['GET', 'POST'])
def new():
    with connection() as db:
        cats, feats = options(db)
        if request.method == 'POST':
            data, selected, errors = validate(request.form, db)
            if errors:
                for err in errors: flash(err, 'error')
            else:
                cursor = db.execute('''INSERT INTO smartwatches
                    (id_categoria,nombre,modelo,precio,tamano_mm,tipo_pantalla,compatibilidad,descripcion)
                    VALUES (?,?,?,?,?,?,?,?)''', data)
                db.executemany('INSERT INTO smartwatch_caracteristicas VALUES (?,?)',
                               [(cursor.lastrowid, fid) for fid in selected])
                db.commit()
                flash('Smartwatch registrado correctamente.', 'success')
                return redirect(url_for('catalogo'))
    return render_template('form.html', item=None, categories=cats, features=feats,
                           selected=set(), title='Registrar smartwatch')


@app.route('/editar/<int:watch_id>', methods=['GET', 'POST'])
def edit(watch_id):
    with connection() as db:
        item = db.execute('SELECT * FROM smartwatches WHERE id_smartwatch=?', (watch_id,)).fetchone()
        if item is None: abort(404)
        cats, feats = options(db)
        selected = {r['id_caracteristica'] for r in db.execute(
            'SELECT id_caracteristica FROM smartwatch_caracteristicas WHERE id_smartwatch=?', (watch_id,))}
        if request.method == 'POST':
            data, selected, errors = validate(request.form, db)
            if errors:
                for err in errors: flash(err, 'error')
            else:
                db.execute('''UPDATE smartwatches SET id_categoria=?, nombre=?, modelo=?,
                    precio=?, tamano_mm=?, tipo_pantalla=?, compatibilidad=?, descripcion=?
                    WHERE id_smartwatch=?''', (*data, watch_id))
                db.execute('DELETE FROM smartwatch_caracteristicas WHERE id_smartwatch=?', (watch_id,))
                db.executemany('INSERT INTO smartwatch_caracteristicas VALUES (?,?)',
                               [(watch_id, fid) for fid in selected])
                db.commit()
                flash('Smartwatch actualizado correctamente.', 'success')
                return redirect(url_for('catalogo'))
    return render_template('form.html', item=item, categories=cats, features=feats,
                           selected=selected, title='Editar smartwatch')


@app.route('/eliminar/<int:watch_id>', methods=['POST'])
def delete(watch_id):
    with connection() as db:
        result = db.execute('DELETE FROM smartwatches WHERE id_smartwatch=?', (watch_id,))
        db.commit()
    if result.rowcount == 0: abort(404)
    flash('Smartwatch eliminado correctamente.', 'success')
    return redirect(url_for('catalogo'))


initialize()

if __name__ == '__main__':
    app.run(debug=True, host='127.0.0.1', port=int(os.environ.get('PORT', 5000)))
