"""Pruebas de la aplicación web con una base de datos temporal."""
import importlib
import sqlite3

import pytest


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setenv('JMATCH_DB', str(tmp_path / 'test.db'))
    import app as modulo
    modulo = importlib.reload(modulo)
    return modulo.app.test_client()


def test_paginas_principales(cliente):
    for url in ('/', '/catalogo', '/historial', '/nuevo'):
        assert cliente.get(url).status_code == 200


def test_consulta_se_guarda_y_se_explica(cliente):
    r = cliente.post('/', data={'texto': 'quiero contestar llamadas, hasta 100 mil'})
    assert r.status_code == 302
    pagina = cliente.get(r.headers['Location']).get_data(as_text=True)
    assert 'Así entendí tu mensaje' in pagina and 'Llamadas desde el reloj' in pagina
    assert 'quiero contestar llamadas' in cliente.get('/historial').get_data(as_text=True)


def test_api(cliente):
    r = cliente.post('/api/recomendar', json={'texto': 'para nadar y correr, hasta 130 mil'})
    assert r.status_code == 200 and r.json['recomendaciones'][0]['nombre'] == 'SmartBand Deportiva'
    assert cliente.post('/api/recomendar', json={}).status_code == 400


def test_crud_sigue_funcionando(cliente):
    r = cliente.post('/nuevo', data={'nombre': 'Reloj de prueba', 'modelo': 'T-1', 'id_categoria': '1',
                                     'precio': '99000', 'caracteristicas': ['1']})
    assert r.status_code == 302
    assert 'Reloj de prueba' in cliente.get('/catalogo').get_data(as_text=True)


def test_migra_base_del_corte_I(tmp_path, monkeypatch):
    ruta = tmp_path / 'corte1.db'
    db = sqlite3.connect(ruta)
    db.executescript('''CREATE TABLE caracteristicas (id_caracteristica INTEGER PRIMARY KEY AUTOINCREMENT,
                        nombre TEXT NOT NULL UNIQUE, descripcion TEXT);''')
    db.close()
    monkeypatch.setenv('JMATCH_DB', str(ruta))
    import app as modulo
    importlib.reload(modulo)
    columnas = [r[1] for r in sqlite3.connect(ruta).execute('PRAGMA table_info(caracteristicas)')]
    assert 'palabras_clave' in columnas
