"""Pruebas del motor de recomendación (sin base de datos)."""
import pytest

from datos_iniciales import CARACTERISTICAS, SMARTWATCHES
from recomendador import extraer_compatibilidad, extraer_presupuesto, extraer_tamano, interpretar, normalizar, recomendar

FEATS = [dict(nombre=n, palabras_clave=k) for n, _, k in CARACTERISTICAS]
CATALOGO = [dict(w, id_smartwatch=i) for i, w in enumerate(SMARTWATCHES, 1)]


@pytest.mark.parametrize('texto, esperado', [
    ('menos de 150 mil', (None, 150_000)),
    ('que no pase de 200.000', (None, 200_000)),
    ('mi presupuesto es $180,000', (None, 180_000)),
    ('hasta 130k', (None, 130_000)),
    ('entre 80 y 150 mil', (80_000, 150_000)),
    ('de 46 mm y que la bateria dure 3 dias', (None, None)),
])
def test_presupuesto(texto, esperado):
    assert extraer_presupuesto(normalizar(texto)) == esperado


@pytest.mark.parametrize('texto, esperado', [
    ('tengo la muñeca delgada', ('pequeno', None)),
    ('quiero pantalla grande', ('grande', None)),
    ('que no sea muy grande', ('pequeno', None)),
    ('de 41mm', (None, 41)),
])
def test_tamano(texto, esperado):
    assert extraer_tamano(normalizar(texto)) == esperado


def nombres(texto):
    return interpretar(texto, FEATS).nombres_funciones


def test_entiende_errores_de_escritura():
    assert 'Llamadas desde el reloj' in nombres('para contestar yamadas')
    assert 'Responder WhatsApp' in nombres('responder wasap con audios')


def test_negacion():
    perfil = interpretar('no necesito llamadas, solo que mida el sueño', FEATS)
    assert 'Llamadas desde el reloj' in perfil.excluidas
    assert perfil.nombres_funciones == ['Monitoreo del sueño']


def test_palabras_generales_no_activan_funciones():
    assert nombres('quiero ver algo bonito') == []


def test_recomienda_dentro_del_presupuesto():
    perfil = interpretar('contestar llamadas, muñeca delgada, menos de 150 mil', FEATS)
    recs = recomendar(perfil, CATALOGO)
    assert recs and all(r['reloj']['precio'] <= 150_000 * 1.25 for r in recs)
    assert recs[0]['reloj']['tamano_mm'] <= 42
    assert 'Llamadas desde el reloj' in recs[0]['cumple']


def test_reloj_infantil_para_ninos():
    perfil = interpretar('para mi hijo que no tiene celular, saber donde esta', FEATS)
    assert perfil.para_ninos
    assert recomendar(perfil, CATALOGO)[0]['reloj']['categoria'] == 'Infantil 4G'


def test_no_recomienda_infantil_a_adultos():
    perfil = interpretar('quiero contestar llamadas', FEATS)
    assert all(r['reloj']['categoria'] != 'Infantil 4G' for r in recomendar(perfil, CATALOGO))


def test_explicacion_menciona_limitaciones():
    perfil = interpretar('responder whatsapp y ver mapas', FEATS)
    texto = ' '.join(recomendar(perfil, CATALOGO)[0]['explicacion'])
    assert 'celular vinculado' in texto


@pytest.mark.parametrize('texto, esperado', [
    ('tengo iphone', 'iOS'),
    ('mi celular es android', 'Android'),
    ('responder con audios', None),        # "audios" no debe confundirse con iOS
])
def test_compatibilidad(texto, esperado):
    assert extraer_compatibilidad(normalizar(texto)) == esperado
