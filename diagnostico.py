"""
Diagnóstico de una página: lista sus campos, listas desplegables, botones e
imágenes con el selector que se debe copiar en sitios.py.

Uso:
    python diagnostico.py URL

Abre la página en una ventana visible. Si hay que hacer clic en algo antes de
llegar al formulario (por ejemplo, aceptar términos), hágalo en esa ventana y
luego vuelva a esta consola y oprima Entrar. El resultado queda en pantalla y en
la carpeta "diagnostico" (captura de la página, código HTML y lista de campos).
"""

import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from robot import abrir_navegador

SCRIPT = r"""
() => {
  const sel = (el) => {
    if (el.id) return '#' + CSS.escape(el.id);
    if (el.name) return el.tagName.toLowerCase() + '[name="' + el.name + '"]';
    return '';
  };
  const etiqueta = (el) => {
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) return l.innerText.trim(); }
    const l = el.closest('label'); if (l) return l.innerText.trim();
    return (el.getAttribute('placeholder') || el.getAttribute('aria-label') || el.getAttribute('title') || '').trim();
  };
  const filas = [];
  document.querySelectorAll('input, select, textarea, button, img, canvas, iframe').forEach(el => {
    const tipo = el.tagName.toLowerCase() + (el.type ? ':' + el.type : '');
    if (tipo.endsWith(':hidden')) return;
    let texto = etiqueta(el);
    if (el.tagName === 'BUTTON' || el.type === 'submit' || el.type === 'button') texto = (el.innerText || el.value || texto).trim();
    if (el.tagName === 'IMG') texto = (el.alt || '') + ' ' + (el.src || '').slice(0, 80);
    if (el.tagName === 'IFRAME') texto = (el.src || '').slice(0, 100);
    let opciones = '';
    if (el.tagName === 'SELECT') opciones = Array.from(el.options).map(o => o.text.trim()).join(' | ');
    filas.push({tipo, selector: sel(el), texto: texto.slice(0, 80), opciones});
  });
  // Textos con pregunta (posibles preguntas de verificación)
  document.querySelectorAll('span[id], label[id], div[id], p[id], td[id]').forEach(el => {
    const t = (el.innerText || '').trim();
    if (t && t.length < 200 && /[¿?]/.test(t) && el.children.length === 0)
      filas.push({tipo: 'pregunta', selector: sel(el), texto: t.slice(0, 80), opciones: ''});
  });
  return filas;
}
"""


def main():
    url = sys.argv[1] if len(sys.argv) > 1 else input("Dirección de la página que se va a revisar: ").strip()
    if not url:
        print(__doc__)
        sys.exit(1)
    salida = Path("diagnostico")
    salida.mkdir(exist_ok=True)

    with sync_playwright() as p:
        navegador = abrir_navegador(p, headless=False)
        pagina = navegador.new_page()
        pagina.goto(url, wait_until="domcontentloaded")
        input("Cuando el formulario esté a la vista en la ventana, oprima Entrar aquí... ")

        lineas = []
        marcos = [pagina.main_frame] + [f for f in pagina.frames if f != pagina.main_frame]
        for n, marco in enumerate(marcos):
            try:
                filas = marco.evaluate(SCRIPT)
            except Exception:
                continue
            if not filas:
                continue
            titulo = "PÁGINA PRINCIPAL" if n == 0 else f"MARCO INTERNO {n}: {marco.url[:100]}"
            lineas.append(f"\n=== {titulo} ===")
            for f in filas:
                linea = f"{f['tipo']:<18} {f['selector'] or '(sin id ni name)':<40} {f['texto']}"
                if f["opciones"]:
                    linea += f"\n{'':<18} opciones: {f['opciones']}"
                lineas.append(linea)
        if any("recaptcha" in (fr.url or "") for fr in pagina.frames):
            lineas.append("\nATENCIÓN: la página usa reCAPTCHA ('No soy un robot'). Ese tipo de captcha no se puede "
                          "mostrar dentro del aplicativo; para este sitio el contratista debe descargar y subir el PDF.")

        texto = "\n".join(lineas)
        print(texto)
        (salida / "campos.txt").write_text(texto, encoding="utf-8")
        (salida / "pagina.html").write_text(pagina.content(), encoding="utf-8")
        pagina.screenshot(path=str(salida / "pagina.png"), full_page=True)
        print(f"\nResultado guardado en la carpeta {salida.resolve()}")
        navegador.close()


if __name__ == "__main__":
    main()