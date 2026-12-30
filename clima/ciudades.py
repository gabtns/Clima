"""Ciudades de acceso rápido y ciudades de referencia para nombrar la zona de cada alerta."""

# clave: (nombre, provincia, latitud, longitud)
PRINCIPALES = {
    "rosario": ("Rosario", "Santa Fe", -32.95, -60.64),
    "buenos-aires": ("Buenos Aires", "Ciudad Autónoma", -34.61, -58.38),
    "cordoba": ("Córdoba", "Córdoba", -31.42, -64.18),
    "mendoza": ("Mendoza", "Mendoza", -32.89, -68.84),
    "salta": ("Salta", "Salta", -24.79, -65.41),
    "mar-del-plata": ("Mar del Plata", "Buenos Aires", -38.00, -57.55),
    "comodoro-rivadavia": ("Comodoro Rivadavia", "Chubut", -45.86, -67.50),
    "ushuaia": ("Ushuaia", "Tierra del Fuego", -54.80, -68.30),
}

# Ordenadas de mayor a menor importancia: se nombran primero las primeras.
REFERENCIA = [
    ("Buenos Aires", -34.61, -58.38), ("Córdoba", -31.42, -64.18), ("Rosario", -32.95, -60.64),
    ("Mendoza", -32.89, -68.84), ("San Miguel de Tucumán", -26.82, -65.22), ("La Plata", -34.92, -57.95),
    ("Mar del Plata", -38.00, -57.55), ("Salta", -24.79, -65.41), ("Santa Fe", -31.63, -60.70),
    ("San Juan", -31.54, -68.53), ("Resistencia", -27.45, -58.99), ("Neuquén", -38.95, -68.06),
    ("Santiago del Estero", -27.80, -64.26), ("Corrientes", -27.47, -58.83), ("Posadas", -27.37, -55.90),
    ("Bahía Blanca", -38.72, -62.27), ("Jujuy", -24.19, -65.30), ("Paraná", -31.73, -60.53),
    ("Formosa", -26.18, -58.17), ("San Luis", -33.30, -66.34), ("La Rioja", -29.41, -66.86),
    ("Catamarca", -28.47, -65.78), ("Santa Rosa", -36.62, -64.29), ("Comodoro Rivadavia", -45.86, -67.50),
    ("Río Cuarto", -33.13, -64.35), ("Bariloche", -41.13, -71.31), ("Trelew", -43.25, -65.31),
    ("Río Gallegos", -51.62, -69.22), ("Ushuaia", -54.80, -68.30), ("Viedma", -40.81, -63.00),
    ("Rawson", -43.30, -65.10), ("Puerto Madryn", -42.77, -65.04), ("Tandil", -37.32, -59.13),
    ("San Rafael", -34.62, -68.33), ("Concordia", -31.39, -58.02), ("San Nicolás", -33.33, -60.21),
    ("Pergamino", -33.89, -60.57), ("Junín", -34.59, -60.95), ("Olavarría", -36.89, -60.32),
    ("Villa María", -32.41, -63.24), ("Rafaela", -31.25, -61.49), ("Venado Tuerto", -33.75, -61.97),
    ("Reconquista", -29.15, -59.65), ("Gualeguaychú", -33.01, -58.52), ("Villa Mercedes", -33.68, -65.46),
    ("Río Grande", -53.79, -67.70), ("General Roca", -39.03, -67.58), ("Esquel", -42.91, -71.32),
    ("Zapala", -38.90, -70.07), ("Oberá", -27.49, -55.12), ("Puerto Iguazú", -25.60, -54.57),
    ("Goya", -29.14, -59.26), ("Paso de los Libres", -29.71, -57.09), ("Mercedes, Corrientes", -29.18, -58.08),
    ("Tartagal", -22.52, -63.80), ("Orán", -23.14, -64.32), ("Presidencia Roque Sáenz Peña", -26.79, -60.44),
    ("Azul", -36.78, -59.86), ("Trenque Lauquen", -35.97, -62.73), ("Pehuajó", -35.81, -61.90),
    ("Necochea", -38.55, -58.74), ("Tres Arroyos", -38.37, -60.28), ("San Francisco", -31.43, -62.08),
    ("Marcos Juárez", -32.70, -62.11), ("Casilda", -33.04, -61.17), ("Cañada de Gómez", -32.82, -61.39),
    ("San Martín de los Andes", -40.16, -71.35), ("Malargüe", -35.48, -69.58), ("Tinogasta", -28.06, -67.56),
    ("Chilecito", -29.16, -67.50), ("Cafayate", -26.07, -65.98), ("El Calafate", -50.34, -72.26),
    ("Caleta Olivia", -46.44, -67.53), ("Puerto Deseado", -47.75, -65.90), ("Perito Moreno", -46.59, -70.93),
    ("General Pico", -35.66, -63.75), ("Añatuya", -28.46, -62.83), ("Termas de Río Hondo", -27.50, -64.86),
]
