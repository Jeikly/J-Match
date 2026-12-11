PRAGMA foreign_keys = ON;

-- ===== Corte I: catálogo =====
CREATE TABLE IF NOT EXISTS categorias (
 id_categoria INTEGER PRIMARY KEY AUTOINCREMENT,
 nombre TEXT NOT NULL UNIQUE,
 descripcion TEXT
);
CREATE TABLE IF NOT EXISTS smartwatches (
 id_smartwatch INTEGER PRIMARY KEY AUTOINCREMENT,
 id_categoria INTEGER NOT NULL,
 nombre TEXT NOT NULL,
 modelo TEXT NOT NULL,
 precio INTEGER NOT NULL CHECK(precio >= 0),
 tamano_mm INTEGER CHECK(tamano_mm IS NULL OR tamano_mm > 0),
 tipo_pantalla TEXT,
 compatibilidad TEXT,
 descripcion TEXT,
 FOREIGN KEY (id_categoria) REFERENCES categorias(id_categoria) ON DELETE RESTRICT
);
-- palabras_clave: frases separadas por ";" con las que un comprador suele
-- pedir esta función. Es el "vocabulario" que usa el asistente (Corte II).
CREATE TABLE IF NOT EXISTS caracteristicas (
 id_caracteristica INTEGER PRIMARY KEY AUTOINCREMENT,
 nombre TEXT NOT NULL UNIQUE,
 descripcion TEXT,
 palabras_clave TEXT
);
CREATE TABLE IF NOT EXISTS smartwatch_caracteristicas (
 id_smartwatch INTEGER NOT NULL,
 id_caracteristica INTEGER NOT NULL,
 PRIMARY KEY (id_smartwatch,id_caracteristica),
 FOREIGN KEY (id_smartwatch) REFERENCES smartwatches(id_smartwatch) ON DELETE CASCADE,
 FOREIGN KEY (id_caracteristica) REFERENCES caracteristicas(id_caracteristica) ON DELETE RESTRICT
);

-- ===== Cortes II y III: asistente de recomendación =====
-- RF-07: cada consulta del comprador queda registrada con lo que el asistente entendió.
CREATE TABLE IF NOT EXISTS consultas (
 id_consulta INTEGER PRIMARY KEY AUTOINCREMENT,
 texto TEXT NOT NULL,
 presupuesto_min INTEGER CHECK(presupuesto_min IS NULL OR presupuesto_min >= 0),
 presupuesto_max INTEGER CHECK(presupuesto_max IS NULL OR presupuesto_max >= 0),
 tamano_preferido TEXT,
 compatibilidad TEXT,
 funciones_detectadas TEXT,
 fecha TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
-- RF-09 / RF-10: recomendaciones generadas para cada consulta, con su puntaje y explicación.
CREATE TABLE IF NOT EXISTS recomendaciones (
 id_consulta INTEGER NOT NULL,
 id_smartwatch INTEGER NOT NULL,
 posicion INTEGER NOT NULL CHECK(posicion > 0),
 puntaje INTEGER NOT NULL CHECK(puntaje BETWEEN 0 AND 100),
 explicacion TEXT,
 PRIMARY KEY (id_consulta,id_smartwatch),
 FOREIGN KEY (id_consulta) REFERENCES consultas(id_consulta) ON DELETE CASCADE,
 FOREIGN KEY (id_smartwatch) REFERENCES smartwatches(id_smartwatch) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_smartwatches_categoria ON smartwatches(id_categoria);
CREATE INDEX IF NOT EXISTS idx_smartwatches_precio ON smartwatches(precio);
CREATE INDEX IF NOT EXISTS idx_sc_caracteristica ON smartwatch_caracteristicas(id_caracteristica);
CREATE INDEX IF NOT EXISTS idx_recomendaciones_consulta ON recomendaciones(id_consulta);
