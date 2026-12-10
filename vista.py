"""Vista en vivo de la página en la que trabaja el aplicativo (modo por enlace).

La imagen de la página se guarda como archivo dentro de la carpeta del componente "vista_robot",
que Streamlit sirve por la misma dirección y puerto del aplicativo; el componente (vista_robot/
index.html) la vuelve a leer varias veces por segundo y envía cada clic de la persona, que el
aplicativo repite en la página. No hace falta ningún puerto adicional.

Cada consulta tiene su propia imagen, con un nombre secreto, para que nadie más la vea.
"""
import os
from pathlib import Path

import streamlit.components.v1 as componentes

CARPETA = Path(__file__).resolve().parent / "vista_robot"
_componente = componentes.declare_component("vista_robot", path=str(CARPETA))


def ruta_imagen(clave: str) -> Path:
    return CARPETA / f"img_{clave}.png"


def publicar(ruta: Path, imagen: bytes | None):
    """Escribe la imagen de forma atómica (o la borra si imagen es None)."""
    if imagen is None:
        try:
            ruta.unlink()
        except FileNotFoundError:
            pass
        return
    temporal = ruta.with_suffix(".tmp")
    temporal.write_bytes(imagen)
    os.replace(temporal, ruta)


def limpiar():
    """Borra imágenes que hayan quedado de consultas anteriores."""
    for f in CARPETA.glob("img_*.png"):
        try:
            f.unlink()
        except OSError:
            pass


def mostrar(clave: str, ancho: int, alto: int, llave: str = "vista_vivo"):
    """Dibuja la vista en vivo y devuelve el último clic de la persona ({x, y, n, t}) o None."""
    return _componente(archivo=f"img_{clave}.png", ancho=ancho, alto=alto, intervalo=400, key=llave, default=None)