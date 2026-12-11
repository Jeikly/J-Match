# J-Match — Asistente inteligente para elegir smartwatches

**Proyecto final · Nuevas Tecnologías (SEP149)** · Equipo **J-Soft** · Jeikly Anderson Torres Castro
Docente: Yurleidis Vanesa Contreras Ortiz

![Asistente J-Match](docs/gif/01_asistente.gif)

## El problema

Mucha gente quiere un reloj inteligente pero no sabe cuál comprar: ¿lo quiero para contestar llamadas, para
responder WhatsApp, para hacer deporte o para medir el sueño? ¿De 41 mm para una muñeca delgada o uno *Ultra*
de 49 mm? Las fichas usan términos técnicos (AMOLED, TFT, Bluetooth, 4G) y el comprador termina pidiendo
asesoría por WhatsApp o comprando un modelo que no le sirve. Lo vivo en mi tienda de smartwatches: las mismas
preguntas se repiten todos los días.

## La solución

J-Match es una aplicación web donde el comprador **escribe con sus propias palabras** lo que necesita y recibe
las 3 mejores opciones del catálogo, **con una explicación** de por qué le sirven y qué limitaciones tienen.

> «Quiero contestar llamadas y ver mis mensajes de WhatsApp. Tengo la muñeca delgada y mi presupuesto es de 150 mil.»
> → **Smartwatch Mini 41 mm con Llamadas** · $80.000 · 95/100 · *Cumple las 2 funciones que pediste…*

| Módulo | Qué hace | Requisito |
|---|---|---|
| Asistente | Recibe la consulta en lenguaje natural | RF-07 |
| Intérprete (PLN) | Detecta funciones, presupuesto, tamaño, celular y si es para un niño | RF-08 |
| Recomendador | Puntúa el catálogo (0–100) y elige las 3 mejores | RF-09 |
| Explicación | Dice qué cumple, qué falta, precio vs. presupuesto, tamaño y advertencias | RF-10 |
| Historial | Guarda cada consulta y lo que se recomendó | RF-07 |
| Catálogo (CRUD) | Administra relojes y funciones verificadas (Corte I) | RF-01 a RF-06 |
| API JSON | `POST /api/recomendar` para integrarlo con otras apps (WhatsApp, n8n, tienda) | — |

## ¿Dónde está la IA? (decisión técnica)

El intérprete usa **procesamiento de lenguaje natural con scikit-learn** (`recomendador.py`):

1. **Normaliza** el texto (minúsculas, sin tildes).
2. **Extrae datos con reglas**: presupuesto («menos de 150 mil», «200.000», «entre 80 y 150 mil»), tamaño
   («muñeca delgada», «pantalla grande», «41 mm»), celular (iPhone/Android) y si es para un niño.
3. **Detecta funciones con un modelo TF-IDF de n-gramas de caracteres + similitud coseno**: cada fragmento del
   mensaje se compara con el vocabulario de cada función guardado en la base de datos
   (`caracteristicas.palabras_clave`). Como compara pedazos de letras, entiende errores de escritura:
   «wasap» → *Responder WhatsApp*, «contestar yamadas» → *Llamadas*. También reconoce negaciones
   («no necesito llamadas»).
4. **Puntúa** cada reloj: funciones 60 %, presupuesto 20 %, tamaño 12 %, similitud con la descripción 5 %,
   compatibilidad 3 %. Descarta los que superan el presupuesto en más de 25 %.
5. **Explica** el resultado en lenguaje natural.

**¿Por qué no un chatbot generativo (ChatGPT/Gemini)?** Porque en una tienda una especificación inventada es un
cliente insatisfecho o una devolución. Con este enfoque J-Match **solo recomienda relojes y funciones que existen
en el catálogo verificado**, cada recomendación es explicable (se sabe qué frase activó cada función), funciona
sin internet, no tiene costo por consulta y no envía datos del cliente a terceros. La IA generativa sí se usó
como **asistente de desarrollo** (ver bitácora).

## Arquitectura

```
Navegador ──► Flask (app.py) ──► recomendador.py (scikit-learn) ──► SQLite (jmatch.db)
                 │                                                     ├─ categorias, smartwatches
                 └─ /api/recomendar (JSON)                             ├─ caracteristicas (+ palabras_clave)
                                                                       ├─ smartwatch_caracteristicas (N:M)
                                                                       └─ consultas ─1:N─ recomendaciones
```

## Ejecutar en Windows

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Abrir <http://127.0.0.1:5000>. La primera vez se crea `jmatch.db` con el catálogo inicial (14 relojes).
Si ya tenías la base del Corte I, se migra sola (agrega `palabras_clave` y las tablas nuevas).
En macOS/Linux: `python3 -m venv .venv`, `source .venv/bin/activate`, `pip install -r requirements.txt`, `python app.py`.

## Pruebas

```powershell
python -m pytest -q
```

25 pruebas: extracción de presupuesto, tamaño y celular, errores de escritura, negaciones, presupuesto, relojes
infantiles, explicaciones, rutas web, API, CRUD y migración de la base del Corte I.

## API

```http
POST /api/recomendar
Content-Type: application/json

{"texto": "para nadar y correr, hasta 130 mil"}
```

Responde con lo que entendió (`entendido`) y las recomendaciones con `puntaje`, `cumple`, `faltan` y `explicacion`.

## Datos

El catálogo inicial (`datos_iniciales.py`) se construyó con las fichas de productos de la tienda
**Celuespecial** (Barranquilla, diciembre de 2026). Solo se registraron funciones descritas en cada ficha; los
precios son de referencia en COP. Las mediciones de salud de estos relojes son de referencia y no reemplazan un
dispositivo médico.

## Evolución por cortes

- **Corte I:** problema, requisitos, modelo de datos, prototipo y CRUD de smartwatches.
- **Corte II:** vocabulario de funciones en la base de datos, intérprete de lenguaje natural y recomendador.
- **Corte III:** explicación de resultados, historial de consultas, API, pruebas automatizadas y catálogo real.

## Limitaciones y trabajo futuro

- Uso académico/local: no tiene inicio de sesión para el panel de catálogo ni protección CSRF. Antes de
  publicarlo hay que agregarlos y definir `SECRET_KEY` como variable de entorno.
- El vocabulario está en español colombiano; se amplía editando `palabras_clave`.
- Próximos pasos: conectar la API con WhatsApp mediante n8n, y sincronizar el catálogo con la tienda en línea.
