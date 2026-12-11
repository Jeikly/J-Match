"""Motor de recomendación de J-Match (Cortes II y III).

Convierte lo que el comprador escribe en lenguaje natural ("quiero uno para
contestar llamadas y ver WhatsApp, para muñeca delgada, menos de 200 mil") en
un perfil estructurado y lo compara con el catálogo verificado.

Decisión técnica: la interpretación usa un modelo de PLN local
(TF-IDF de n-gramas de caracteres + similitud coseno, de scikit-learn) en lugar
de un modelo generativo externo. Así:
  * solo se recomiendan relojes y funciones que existen en la base de datos
    (no se inventan especificaciones);
  * tolera errores de escritura ("yamadas", "whatsap") porque compara
    fragmentos de letras y no palabras exactas;
  * cada resultado se puede explicar (sabemos qué frase activó cada función);
  * funciona sin internet, sin costo y sin enviar datos del cliente a terceros.

El módulo no depende de Flask ni de SQLite: recibe listas de diccionarios y
devuelve diccionarios, lo que facilita probarlo (ver tests/).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

# Similitud mínima para aceptar que un fragmento del texto pide una función.
UMBRAL_FUNCION = 0.62
# Un reloj que supera el presupuesto en más de este porcentaje se descarta.
TOLERANCIA_PRESUPUESTO = 0.25
# Recomendaciones por debajo de este puntaje no se muestran (son ruido).
PUNTAJE_MINIMO = 40

STOPWORDS = {
    'a', 'al', 'algo', 'con', 'de', 'del', 'el', 'en', 'es', 'esta', 'este', 'la', 'las', 'lo', 'los',
    'me', 'mi', 'mis', 'muy', 'o', 'para', 'pero', 'por', 'que', 'quiero', 'se', 'si', 'su', 'sus',
    'te', 'tenga', 'tener', 'un', 'una', 'uno', 'unos', 'y', 'ya', 'yo', 'busco', 'necesito',
    'reloj', 'smartwatch', 'relojes', 'pueda', 'poder', 'sirva', 'tambien', 'como', 'mas', 'menos',
    'hasta', 'mil', 'pesos', 'presupuesto', 'tengo', 'cual', 'recomiendas', 'favor', 'hola',
    # verbos y palabras muy generales que, solas, no indican una función
    'ver', 'vea', 'entre', 'solo', 'sea', 'mida', 'medir', 'cuando', 'salgo', 'tiene', 'usar', 'hacer',
    'sirve', 'bueno', 'buena', 'barato', 'economico', 'anos', 'dia', 'todo', 'nada', 'algun', 'alguna',
    'celular', 'telefono', 'bonito', 'bonita',
}
NEGACIONES = ('sin', 'no necesito', 'no me interesa', 'no quiero', 'no requiero', 'no importa', 'no hace falta')
PALABRAS_NINOS = ('nino', 'nina', 'ninos', 'hijo', 'hija', 'hijos', 'infantil', 'colegio', 'escuela', 'mi pequeno')
NOTAS_POR_FUNCION = {
    'Responder WhatsApp': 'Las funciones de WhatsApp requieren tener el celular vinculado y configurado.',
    'Mapas y navegación': 'Los mapas se muestran desde la app del celular vinculado.',
    'Ritmo cardíaco y oxígeno': 'Las mediciones de salud son de referencia y no reemplazan un dispositivo médico.',
    'Presión arterial': 'Las mediciones de salud son de referencia y no reemplazan un dispositivo médico.',
    'GPS y 4G propio': 'Los relojes 4G necesitan una SIM con plan de datos.',
}


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes y sin signos: 'Muñeca' -> 'muneca'."""
    texto = unicodedata.normalize('NFD', (texto or '').lower())
    texto = ''.join(c for c in texto if unicodedata.category(c) != 'Mn')
    return re.sub(r'[^a-z0-9$.,\s]', ' ', texto)


def pesos(valor: int | None) -> str:
    return '—' if valor is None else '$' + f'{valor:,.0f}'.replace(',', '.')


# ---------------------------------------------------------------- extracción
@dataclass
class Perfil:
    """Lo que el asistente entendió de la consulta (RF-07 / RF-08)."""
    texto: str
    funciones: list[dict] = field(default_factory=list)   # {nombre, evidencia, confianza}
    excluidas: list[str] = field(default_factory=list)
    presupuesto_min: int | None = None
    presupuesto_max: int | None = None
    tamano: str | None = None          # 'pequeno' | 'grande'
    tamano_mm: int | None = None
    compatibilidad: str | None = None  # 'iOS' | 'Android'
    para_ninos: bool = False

    @property
    def nombres_funciones(self) -> list[str]:
        return [f['nombre'] for f in self.funciones]

    def resumen(self) -> dict:
        tam = {'pequeno': 'Compacto (muñeca delgada)', 'grande': 'Grande'}.get(self.tamano)
        if self.tamano_mm:
            tam = f'Cerca de {self.tamano_mm} mm'
        return {
            'funciones': self.funciones,
            'excluidas': self.excluidas,
            'presupuesto': (f'Entre {pesos(self.presupuesto_min)} y {pesos(self.presupuesto_max)}'
                            if self.presupuesto_min and self.presupuesto_max else
                            f'Hasta {pesos(self.presupuesto_max)}' if self.presupuesto_max else
                            f'Desde {pesos(self.presupuesto_min)}' if self.presupuesto_min else 'No indicado'),
            'tamano': tam or 'No indicado',
            'compatibilidad': self.compatibilidad or 'No indicada',
            'para_ninos': self.para_ninos,
        }


_NUM = r'(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*(mil|k|millon(?:es)?|lucas|palos)?'


def _a_pesos(numero: str, unidad: str | None, con_contexto: bool) -> int | None:
    if re.fullmatch(r'\d{1,3}(?:[.,]\d{3})+', numero):
        valor = float(numero.replace('.', '').replace(',', ''))
    else:
        valor = float(numero.replace(',', '.'))
    if unidad in ('mil', 'k', 'lucas'):
        valor *= 1_000
    elif unidad and (unidad.startswith('millon') or unidad == 'palos'):
        valor *= 1_000_000
    elif valor < 1_000:
        if not con_contexto:
            return None
        valor *= 1_000          # "hasta 200" en una tienda en COP = 200.000
    return int(valor) if valor >= 10_000 else None


def extraer_presupuesto(t: str) -> tuple[int | None, int | None]:
    """Devuelve (mínimo, máximo) en COP a partir del texto normalizado."""
    rango = re.search(r'entre\s+\$?\s*' + _NUM + r'\s+y\s+\$?\s*' + _NUM, t)
    if rango:
        a = _a_pesos(rango.group(1), rango.group(2) or rango.group(4), True)
        b = _a_pesos(rango.group(3), rango.group(4), True)
        if a and b:
            return min(a, b), max(a, b)
    minimo = maximo = None
    for m in re.finditer(r'\$?\s*' + _NUM, t):
        despues = t[m.end():m.end() + 6]
        if re.match(r'\s*(mm|dias|horas|hrs|gb|anos|cm|%)', despues):
            continue
        antes = t[max(0, m.start() - 28):m.start()]
        es_min = re.search(r'(mas de|desde|minimo|por encima de)\s*$', antes)
        es_max = re.search(r'(menos de|hasta|maximo|no mas de|presupuesto( de| es)?|tengo|por debajo de|'
                           r'que no (pase|supere) (de|los)?|alrededor de|unos|cuesta|precio de|de)\s*\$?\s*$', antes)
        valor = _a_pesos(m.group(1), m.group(2), bool(es_min or es_max or '$' in t[m.start():m.end()]))
        if valor is None:
            continue
        if es_min:
            minimo = valor
        else:
            maximo = valor
    return minimo, maximo


def extraer_tamano(t: str) -> tuple[str | None, int | None]:
    mm = re.search(r'\b(3[6-9]|4[0-9]|5[0-2])\s*mm\b', t)
    if mm:
        return None, int(mm.group(1))
    if re.search(r'no (sea |es |se vea )?(muy |tan |demasiado )?grande', t):
        return 'pequeno', None
    if re.search(r'muneca (delgada|fina|pequena|flaca)|brazo (delgado|fino|pequeno)|mano pequena|'
                 r'compacto|pequeno|pequena|discreto|delicado|liviano|mini\b', t):
        return 'pequeno', None
    if re.search(r'pantalla (grande|amplia)|muneca (gruesa|ancha|grande)|brazo (grueso|ancho)|'
                 r'robusto|grande|que se note|ultra\b', t):
        return 'grande', None
    return None, None


def extraer_compatibilidad(t: str) -> str | None:
    if re.search(r'\b(iphone|ios|apple)\b', t):
        return 'iOS'
    if re.search(r'\b(android|samsung|xiaomi|motorola|redmi|huawei|oppo|tecno)\b', t):
        return 'Android'
    return None


class Interprete:
    """Detecta funciones pedidas comparando fragmentos del texto con el
    vocabulario de cada característica (TF-IDF de n-gramas de caracteres)."""

    def __init__(self, caracteristicas: list[dict]):
        self.frases, self.duenos = [], []
        for c in caracteristicas:
            claves = [c['nombre']] + (c.get('palabras_clave') or '').split(';')
            for frase in claves:
                frase = normalizar(frase).strip()
                if frase:
                    self.frases.append(frase)
                    self.duenos.append(c['nombre'])
        self.vector = TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 4), sublinear_tf=True)
        self.matriz = self.vector.fit_transform(self.frases) if self.frases else None

    def detectar(self, t: str) -> tuple[list[dict], list[str]]:
        tokens = t.replace(',', ' ').replace('.', ' ').split()
        ventanas = []
        for n in (1, 2, 3, 4):
            for i in range(len(tokens) - n + 1):
                v = tokens[i:i + n]
                if v[0] in STOPWORDS or v[-1] in STOPWORDS or any(ch.isdigit() for ch in ''.join(v)):
                    continue
                ventanas.append((i, ' '.join(v)))
        if not ventanas or self.matriz is None:
            return [], []
        sims = cosine_similarity(self.vector.transform([v for _, v in ventanas]), self.matriz)
        mejores: dict[str, dict] = {}
        excluidas: set[str] = set()
        for k, (inicio, texto_ventana) in enumerate(ventanas):
            j = sims[k].argmax()
            confianza = float(sims[k, j])
            if confianza < UMBRAL_FUNCION:
                continue
            nombre = self.duenos[j]
            previo = ' '.join(tokens[max(0, inicio - 2):inicio])  # 2 palabras antes
            if any(re.search(r'(^|\s)' + neg + r'(\s|$)', previo) for neg in NEGACIONES):
                excluidas.add(nombre)
                continue
            if nombre not in mejores or confianza > mejores[nombre]['confianza']:
                mejores[nombre] = {'nombre': nombre, 'evidencia': texto_ventana,
                                   'confianza': round(confianza, 2)}
        funciones = [f for f in mejores.values() if f['nombre'] not in excluidas]
        funciones.sort(key=lambda f: t.find(f['evidencia']))
        return funciones, sorted(excluidas)


def interpretar(texto: str, caracteristicas: list[dict]) -> Perfil:
    t = normalizar(texto)
    perfil = Perfil(texto=texto.strip())
    perfil.presupuesto_min, perfil.presupuesto_max = extraer_presupuesto(t)
    perfil.tamano, perfil.tamano_mm = extraer_tamano(t)
    perfil.compatibilidad = extraer_compatibilidad(t)
    perfil.para_ninos = any(re.search(r'\b' + p + r'\b', t) for p in PALABRAS_NINOS)
    perfil.funciones, perfil.excluidas = Interprete(caracteristicas).detectar(t)
    return perfil


# ------------------------------------------------------------- recomendación
def _ajuste_tamano(perfil: Perfil, tamano: int | None) -> float | None:
    if perfil.tamano_mm:
        if tamano is None:
            return 0.5
        dif = abs(tamano - perfil.tamano_mm)
        return 1.0 if dif <= 2 else 0.5 if dif <= 4 else 0.0
    if perfil.tamano == 'pequeno':
        return 0.5 if tamano is None else 1.0 if tamano <= 42 else 0.0
    if perfil.tamano == 'grande':
        return 0.5 if tamano is None else 1.0 if tamano >= 45 else 0.0
    return None


def recomendar(perfil: Perfil, catalogo: list[dict], limite: int = 3) -> list[dict]:
    """Ordena el catálogo según el perfil (RF-09) y explica cada resultado (RF-10).

    Cada reloj del catálogo es un dict con: id_smartwatch, nombre, modelo, precio,
    tamano_mm, tipo_pantalla, compatibilidad, descripcion, categoria y
    funciones (lista de nombres de características verificadas).
    """
    pedidas = perfil.nombres_funciones
    textos = [f"{w['nombre']} {w.get('descripcion') or ''}" for w in catalogo]
    similitud = [0.0] * len(catalogo)
    if catalogo and perfil.texto:
        vec = TfidfVectorizer(preprocessor=normalizar, stop_words=list(STOPWORDS))
        try:
            m = vec.fit_transform(textos + [perfil.texto])
            similitud = cosine_similarity(m[-1], m[:-1])[0].tolist()
        except ValueError:      # texto sin palabras útiles
            pass

    resultados = []
    for idx, w in enumerate(catalogo):
        tiene = set(w['funciones'])
        cumple = [f for f in pedidas if f in tiene]
        faltan = [f for f in pedidas if f not in tiene]

        # 1) Funciones pedidas (60 %)
        p_func = len(cumple) / len(pedidas) if pedidas else 0.5
        # 2) Presupuesto (20 %)
        p_precio, excede = 1.0, 0.0
        if perfil.presupuesto_max:
            excede = (w['precio'] - perfil.presupuesto_max) / perfil.presupuesto_max
            if excede > TOLERANCIA_PRESUPUESTO:
                continue                      # se descarta
            p_precio = 1.0 if excede <= 0 else max(0.0, 1 - excede * 4)
        if perfil.presupuesto_min and w['precio'] < perfil.presupuesto_min:
            p_precio *= 0.7
        # 3) Tamaño (12 %)
        p_tam = _ajuste_tamano(perfil, w.get('tamano_mm'))
        # 4) Compatibilidad (3 %) y similitud con la descripción (5 %)
        p_comp = 1.0 if not perfil.compatibilidad or perfil.compatibilidad in (w.get('compatibilidad') or '') else 0.0
        total = 60 * p_func + 20 * p_precio + 12 * (0.6 if p_tam is None else p_tam) + 3 * p_comp + 5 * similitud[idx]

        es_infantil = w.get('categoria') == 'Infantil 4G'
        if es_infantil and not perfil.para_ninos and 'GPS y 4G propio' not in pedidas:
            total *= 0.4      # un reloj infantil no se recomienda a un adulto por defecto
        if perfil.para_ninos and not es_infantil:
            total *= 0.6
        resultados.append({
            'reloj': w, 'puntaje': max(0, min(100, round(total))),
            'cumple': cumple, 'faltan': faltan, 'excede': excede, 'ajuste_tamano': p_tam,
        })

    resultados.sort(key=lambda r: (-r['puntaje'], r['reloj']['precio']))
    # Se descartan coincidencias muy débiles, salvo que no haya ninguna mejor.
    utiles = [r for r in resultados if r['puntaje'] >= PUNTAJE_MINIMO] or resultados[:1]
    elegidos = utiles[:limite]
    for pos, r in enumerate(elegidos, start=1):
        r['posicion'] = pos
        r['completa'] = not r['faltan']
        r['explicacion'] = explicar(perfil, r)
    return elegidos


def explicar(perfil: Perfil, r: dict) -> list[str]:
    """Genera la explicación en lenguaje natural de una recomendación (RF-10)."""
    w, frases = r['reloj'], []
    pedidas = perfil.nombres_funciones
    if pedidas:
        if not r['faltan']:
            frases.append(f"Cumple las {len(pedidas)} funciones que pediste: {', '.join(r['cumple']).lower()}.")
        elif r['cumple']:
            frases.append(f"Cumple {len(r['cumple'])} de {len(pedidas)} funciones: {', '.join(r['cumple']).lower()}. "
                          f"No incluye: {', '.join(r['faltan']).lower()}.")
        else:
            frases.append(f"No incluye las funciones que pediste ({', '.join(r['faltan']).lower()}); "
                          "aparece como alternativa por precio y tamaño.")
    else:
        frases.append('No identifiqué funciones específicas; lo sugiero por precio, tamaño y popularidad en el catálogo.')
    if perfil.presupuesto_max:
        if r['excede'] <= 0:
            frases.append(f"Cuesta {pesos(w['precio'])}, dentro de tu presupuesto de {pesos(perfil.presupuesto_max)}.")
        else:
            frases.append(f"Cuesta {pesos(w['precio'])}: supera tu presupuesto en {round(r['excede'] * 100)} %.")
    else:
        frases.append(f"Precio de referencia: {pesos(w['precio'])}.")
    if r['ajuste_tamano'] is not None:
        if w.get('tamano_mm') is None:
            frases.append('La ficha no indica el tamaño de la caja; conviene verlo en tienda.')
        elif r['ajuste_tamano'] >= 1:
            detalle = 'ideal para muñecas delgadas' if (w['tamano_mm'] <= 42) else 'con pantalla grande'
            frases.append(f"Caja de {w['tamano_mm']} mm, {detalle}.")
        else:
            frases.append(f"Ojo: su caja es de {w['tamano_mm']} mm, no coincide con el tamaño que buscas.")
    notas = {NOTAS_POR_FUNCION[f] for f in r['cumple'] if f in NOTAS_POR_FUNCION}
    frases.extend(sorted(notas))
    return frases
