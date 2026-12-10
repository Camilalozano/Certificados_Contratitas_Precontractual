"""
Robot que visita las páginas de las entidades y descarga los certificados.

Corre en un hilo aparte para que la interfaz siga respondiendo. Se comunica con
la interfaz por dos colas:
  - eventos:    lo que el robot le cuenta a la interfaz (avance, captcha, relevo, usuario, asistir, listo, error, fin)
  - respuestas: lo que la persona responde (texto de un captcha, las coordenadas de un clic,
                o "guardar" / "omitir" cuando termina ella misma en la ventana)

Dos formas de trabajar:
  - visible=True  (iniciar.bat): el robot abre una ventana de Chrome que la persona ve. Escribe
    los datos y la persona solo confirma allí (casilla "No soy un robot"). Si el robot no logra
    terminar un certificado, no lo da por perdido: deja la ventana abierta para que la persona
    termine y guarda el certificado apenas aparece.
  - visible=False (iniciar_servidor.bat): el robot trabaja sin ventana.
El robot nunca resuelve un captcha por su cuenta: siempre lo resuelve la persona.
"""

import json
import os
import secrets
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from playwright.sync_api import TimeoutError as PWTimeout
from playwright.sync_api import sync_playwright

TIEMPO_RESPUESTA = 300   # segundos que el robot espera a la persona
TIEMPO_ASISTIR = 600     # segundos que espera a que la persona termine en la ventana
INTERVALO_IMAGEN = 0.4   # segundos entre imágenes de la página en el relevo por enlace
VENTANA = (700, 900)     # tamaño de la página que ve el robot; la imagen del relevo tiene este tamaño

# Streamlit Community Cloud no incluye Chromium. Se instala al primer uso con la
# misma versión de Playwright declarada en requirements.txt.
_CHROMIUM_INSTALL_LOCK = threading.Lock()
_CHROMIUM_PREPARADO = False


def preparar_chromium(p):
    """Instala Chromium solo si aún no existe en el entorno."""
    global _CHROMIUM_PREPARADO
    with _CHROMIUM_INSTALL_LOCK:
        ejecutable = Path(p.chromium.executable_path)
        if ejecutable.is_file():
            _CHROMIUM_PREPARADO = True
            return
        if _CHROMIUM_PREPARADO:
            return

        try:
            resultado = subprocess.run(
                [sys.executable, "-m", "playwright", "install", "chromium"],
                capture_output=True,
                text=True,
                timeout=600,
                check=False,
            )
        except subprocess.TimeoutExpired as e:
            raise RuntimeError(
                "La descarga de Chromium superó los 10 minutos. Intenta de nuevo más tarde."
            ) from e

        if resultado.returncode != 0 or not ejecutable.is_file():
            detalle = (resultado.stderr or resultado.stdout or "").strip()
            if detalle:
                detalle = detalle[-1200:]
            mensaje = "No se pudo instalar Chromium para Playwright."
            if detalle:
                mensaje += f" Detalle: {detalle}"
            raise RuntimeError(mensaje)

        _CHROMIUM_PREPARADO = True



@dataclass
class Evento:
    tipo: str            # "avance", "captcha", "relevo", "usuario", "asistir", "listo", "error", "fin"
    sitio: str = ""      # nombre del certificado
    texto: str = ""      # mensaje o pregunta de verificación
    imagen: bytes = b""  # imagen del captcha, de la página (relevo) o de la página al fallar (error)
    ruta: str = ""       # archivo descargado


class Reintentar(Exception):
    """La página no aceptó la respuesta del captcha: se vuelve a empezar ese sitio."""


class Robot(threading.Thread):
    def __init__(self, tipo: str, numero: str, sitios: list, carpeta: str, visible: bool = False,
                 fecha_expedicion=None, entidad: dict | None = None):
        super().__init__(daemon=True)
        self.tipo = tipo
        self.numero = numero
        self.fecha_expedicion = fecha_expedicion  # objeto date o None
        self.entidad = entidad or {}
        self.sitios = sitios
        self.carpeta = Path(carpeta)
        self.visible = visible
        self.eventos: "queue.Queue[Evento]" = queue.Queue()
        self.respuestas: "queue.Queue[str]" = queue.Queue()
        self._pagina = None
        self._paso = ""
        self._cap = None
        self._escritos = []
        # Vista en vivo (modo por enlace): la última imagen de la página se publica con "publicar"
        # (lo define app.py); "clave" es el nombre secreto de esa imagen.
        self.vista = {"clave": secrets.token_urlsafe(18), "publicar": None}

    # ------------------------------------------------------------------ general
    def run(self):
        self.carpeta.mkdir(parents=True, exist_ok=True)
        perfil = tempfile.mkdtemp(prefix="certificados_")
        try:
            with sync_playwright() as p:
                contexto = self._abrir(p, perfil)
                for sitio in self.sitios:
                    if sitio.get("modo", "robot") == "manual":
                        continue
                    self._paso = ""
                    self._cap = {"descargas": [], "pestanas": [], "pdfs": []}
                    try:
                        anteriores = list(contexto.pages)
                        self._pagina = contexto.new_page()   # primero la nueva: la ventana nunca queda sin pestañas
                    except Exception:   # la persona cerró la ventana de Chrome: se abre otra
                        contexto = self._abrir(p, perfil)
                        anteriores = []
                        self._pagina = contexto.new_page()
                    self._cap["pestanas"].clear()
                    for vieja in anteriores:
                        try:
                            vieja.close()
                        except Exception:
                            pass
                    try:
                        contexto.clear_cookies()
                        self._procesar(contexto, sitio)
                    except Exception as e:  # cada sitio falla por separado
                        imagen = self._diagnostico(sitio)
                        try:
                            terminado = self.visible and self._asistir(contexto, sitio)
                        except Exception:
                            terminado = False
                        if not terminado:
                            self.eventos.put(Evento("error", sitio["nombre"], texto=self._mensaje(e), imagen=imagen))
                try:
                    contexto.close()
                except Exception:
                    pass
        except Exception as e:
            self.eventos.put(Evento("error", "Robot", texto=str(e).strip().splitlines()[0]))
        shutil.rmtree(perfil, ignore_errors=True)
        self.eventos.put(Evento("fin"))

    def _abrir(self, p, perfil):
        contexto = abrir_chrome(p, perfil, visible=self.visible)
        # Tres formas en que puede llegar el PDF: descarga, pestaña nueva o respuesta de la página.
        contexto.on("page", self._pagina_nueva)
        contexto.on("response", lambda r: self._cap["pdfs"].append(r)
                    if self._cap and "application/pdf" in (r.headers.get("content-type") or "") else None)
        return contexto

    def _pagina_nueva(self, pagina):
        pagina.on("download", lambda d: self._cap["descargas"].append(d) if self._cap else None)
        if self._cap is not None and pagina is not self._pagina:
            self._cap["pestanas"].append(pagina)

    def _tiempo(self, sitio, inicio):
        """Anota cuánto tardó cada paso (descargas/<numero>/_diagnostico/tiempos.txt)."""
        try:
            carpeta = self.carpeta / "_diagnostico"
            carpeta.mkdir(exist_ok=True)
            with open(carpeta / "tiempos.txt", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')}  {sitio['clave']:14} {time.time() - inicio:6.1f} s  {self._paso[:70]}\n")
        except Exception:
            pass

    def _mensaje(self, e: Exception) -> str:
        texto = str(e).strip().splitlines()[0] if str(e).strip() else type(e).__name__
        if isinstance(e, PWTimeout):
            texto = "La página tardó demasiado o cambió."
        return f"{texto} (En el paso: {self._paso})" if self._paso else texto

    def _diagnostico(self, sitio) -> bytes:
        """Al fallar, guarda cómo se veía la página (imagen y texto) para poder corregir."""
        try:
            carpeta = self.carpeta / "_diagnostico"
            carpeta.mkdir(exist_ok=True)
            imagen = self._pagina.screenshot(full_page=True)
            (carpeta / f"{sitio['clave']}.png").write_bytes(imagen)
            texto = f"URL: {self._pagina.url}\nPaso: {self._paso}\n\n" + self._pagina.locator("body").inner_text(timeout=5000)
            (carpeta / f"{sitio['clave']}.txt").write_text(texto, encoding="utf-8")
            return imagen
        except Exception:
            return b""

    def _valor(self, plantilla: str, sitio: dict) -> str:
        tipos = sitio.get("tipos")
        if "{tipo}" in plantilla and tipos and self.tipo not in tipos:
            raise RuntimeError("Esta página no ofrece ese tipo de documento.")
        tipo = (tipos or {}).get(self.tipo, self.tipo)
        fecha = ""
        if self.fecha_expedicion:
            fecha = self.fecha_expedicion.strftime(sitio.get("formato_fecha", "%d/%m/%Y"))
        return (plantilla.replace("{numero}", self.numero).replace("{tipo}", tipo)
                .replace("{fecha_expedicion}", fecha)
                .replace("{entidad}", str(self.entidad.get("nombre", "")))
                .replace("{nit}", str(self.entidad.get("nit", ""))))

    def _destino(self, sitio: dict) -> Path:
        return self.carpeta / f"{self.numero}_{sitio['clave']}_{date.today():%Y%m%d}.pdf"

    # ------------------------------------------------------------- un certificado
    def _procesar(self, contexto, sitio: dict):
        nombre = sitio["nombre"]
        pagina, cap = self._pagina, self._cap
        pagina.set_default_timeout(30000)

        pasos = sitio["pasos"]
        pendientes = []   # clics opcionales que no se lograron: se le piden a la persona junto con el captcha
        self._escritos = []   # (selector, valor) de los campos escritos, por si la página los borra al cargar
        maximo = sitio.get("intentos_captcha", 3)
        intentos = 0
        self.eventos.put(Evento("avance", nombre, texto="Abriendo la página"))
        i = 0
        while i < len(pasos):
            paso = pasos[i]
            accion = paso["accion"]
            self._paso = f"{i + 1}. {accion} {paso.get('selector') or paso.get('url') or paso.get('campo') or paso.get('zona') or ''}".strip()
            inicio_paso = time.time()
            try:
                if accion == "ir":
                    pagina.goto(paso["url"], wait_until="domcontentloaded")

                elif accion == "clic":
                    if not self._clic(pagina, paso["selector"]):
                        if not paso.get("opcional"):
                            raise RuntimeError("No se pudo hacer clic en " + paso["selector"].split("||")[0].strip())
                        pendientes.append(paso.get("aviso", "marque también la casilla que falta"))

                elif accion == "seleccionar":
                    self._seleccionar(pagina, paso["selector"], self._valor(paso["valor"], sitio))

                elif accion == "escribir":
                    valor = self._valor(paso["valor"], sitio)
                    if paso.get("teclear"):   # campos con máscara: se escribe tecla por tecla
                        pagina.click(paso["selector"])
                        pagina.locator(paso["selector"]).first.press_sequentially(valor, delay=60)
                    else:
                        pagina.fill(paso["selector"], valor)
                    self._escritos.append((paso["selector"], valor))

                elif accion == "fecha_calendario":
                    # Campo con calendario desplegable (flatpickr): la fecha se fija con el propio
                    # calendario para que la página la registre; si no lo tiene, se escribe.
                    valor = self._valor(paso["valor"], sitio)
                    campo = pagina.locator(paso["selector"]).first
                    campo.wait_for(state="attached")
                    fijada = campo.evaluate(
                        "(el, v) => { if (!el._flatpickr) return false;"
                        " el._flatpickr.setDate(v, true, 'd/m/Y'); return true; }", valor)
                    if not fijada:
                        campo.fill(valor)
                        campo.dispatch_event("change")
                    pagina.wait_for_timeout(300)

                elif accion == "esperar":
                    try:
                        pagina.locator(paso["selector"]).first.wait_for(state="visible", timeout=paso.get("espera", 20) * 1000)
                    except PWTimeout:
                        if intentos:  # venía de un captcha: lo más probable es que no aceptó la respuesta
                            raise Reintentar()
                        raise

                elif accion in ("captcha_imagen", "captcha_pregunta", "captcha_adaptable"):
                    intentos += 1
                    tipo_captcha = accion

                    # La Procuraduría puede mostrar su pregunta escrita tradicional o una
                    # casilla reCAPTCHA. Detectamos la variante presente en la página.
                    if accion == "captcha_adaptable":
                        try:
                            pagina.locator(paso["pregunta"]).first.wait_for(state="visible", timeout=5000)
                            pagina.locator(paso["campo"]).first.wait_for(state="visible", timeout=1000)
                            tipo_captcha = "captcha_pregunta"
                        except PWTimeout:
                            if not self._relevo(pagina, paso, nombre, pendientes):
                                raise RuntimeError(
                                    "Se agotó el tiempo para completar la verificación \"No soy un robot\"."
                                )
                            self.eventos.put(Evento("avance", nombre, texto="Generando el certificado"))
                            self._tiempo(sitio, inicio_paso)
                            i += 1
                            continue

                    if tipo_captcha == "captcha_imagen":
                        evento = Evento("captcha", nombre, texto="Escriba el código que aparece en la imagen",
                                        imagen=pagina.locator(paso["imagen"]).first.screenshot())
                    else:
                        evento = Evento("captcha", nombre, texto=pagina.locator(paso["pregunta"]).first.inner_text().strip())
                    if intentos > 1:
                        evento.texto = "La respuesta anterior no fue aceptada. " + evento.texto
                    self.eventos.put(evento)
                    pagina.fill(paso["campo"], self._esperar_respuesta())
                    self.eventos.put(Evento("avance", nombre, texto="Generando el certificado"))

                elif accion == "relevo_captcha":
                    # La persona hace clic sobre la imagen de la página (casilla "No soy un robot" y,
                    # si Google los pide, los retos de imágenes). Cada clic se repite en la página real.
                    if not self._relevo(pagina, paso, nombre, pendientes):
                        raise RuntimeError("Se agotó el tiempo para completar la verificación \"No soy un robot\".")
                    self.eventos.put(Evento("avance", nombre, texto="Generando el certificado"))

                elif accion == "descargar":
                    if paso.get("selector"):
                        for candidato in paso["selector"].split("||"):
                            try:
                                pagina.click(candidato.strip(), timeout=8000)
                                break
                            except Exception:
                                continue   # la persona pudo oprimirlo antes, o la página ya avanzó
                    if not self._resultado(contexto, pagina, sitio, paso, cap):
                        if intentos:
                            raise Reintentar()
                        raise RuntimeError("La página no mostró el certificado.")
                    return

                else:
                    raise ValueError(f"Paso desconocido: {accion}")
                self._tiempo(sitio, inicio_paso)

            except Reintentar:
                self._tiempo(sitio, inicio_paso)
                if self.visible or intentos >= maximo:
                    raise RuntimeError("La página no aceptó la respuesta de verificación.")
                i = 0  # vuelve a empezar: la página da una pregunta nueva
                continue
            i += 1

        raise RuntimeError("La configuración del sitio no tiene un paso que guarde el certificado.")

    # ------------------------------------------------------------------- apoyo
    def _seleccionar(self, pagina, selector, valor):
        """Elige una opción de una lista por su valor interno o por su texto."""
        lista = pagina.locator(selector).first
        lista.wait_for(state="visible")
        opciones = lista.evaluate("el => [...el.options].map(o => [o.value, o.text.trim()])")
        elegido = next((v for v, _ in opciones if v == valor), None)
        if elegido is None:
            elegido = next((v for v, t in opciones if _plano(t) == _plano(valor)), None)
        if elegido is None:
            raise RuntimeError(f"La lista no tiene la opción «{valor}». Opciones: " + "; ".join(f"{t} ({v})" for v, t in opciones))
        lista.select_option(value=elegido)
        pagina.wait_for_timeout(300)

    def _clic(self, pagina, selector) -> bool:
        """Clic sobre el primer candidato que funcione (candidatos separados por "||"). Para cada
        uno: clic normal, clic forzado (casillas con estilo propio, tapadas por su etiqueta) y, en
        último caso, clic desde la propia página. Si es una casilla, comprueba que quedó marcada."""
        for candidato in [c.strip() for c in selector.split("||") if c.strip()]:
            elemento = pagina.locator(candidato).first
            try:
                elemento.wait_for(state="attached", timeout=4000)
            except Exception:
                continue
            for intento in ("normal", "forzado", "pagina"):
                try:
                    if intento == "normal":
                        elemento.click(timeout=4000)
                    elif intento == "forzado":
                        elemento.click(force=True, timeout=3000)
                    else:
                        elemento.evaluate("el => { el.click(); el.dispatchEvent(new Event('change', {bubbles: true})); }")
                except Exception:
                    continue
                pagina.wait_for_timeout(300)
                try:   # espera corta: si el clic cambió de página, el elemento ya no existe y no hay nada que comprobar
                    marcada = elemento.evaluate(
                        "el => { const c = el.matches('input[type=checkbox],input[type=radio]') ? el"
                        " : (el.querySelector('input[type=checkbox],input[type=radio]')"
                        "    || (el.control && ['checkbox', 'radio'].includes(el.control.type) ? el.control : null));"
                        " return c ? c.checked : null; }", timeout=1500)
                except Exception:
                    marcada = None
                if marcada is not False:   # no es casilla, o quedó marcada
                    return True
        return False

    def _esperar_respuesta(self) -> str:
        try:
            return self.respuestas.get(timeout=TIEMPO_RESPUESTA).strip()
        except queue.Empty:
            raise RuntimeError("Se agotó el tiempo de espera de su respuesta.")

    def _pdf(self, contexto, pagina, destino: Path):
        """Guarda la página como PDF."""
        _sin_cargando(pagina)
        if not self.visible:
            pagina.pdf(path=str(destino), format="Letter", print_background=True)
            return
        import base64  # con ventana visible page.pdf no funciona; se usa el protocolo de Chrome
        cdp = contexto.new_cdp_session(pagina)
        destino.write_bytes(base64.b64decode(cdp.send("Page.printToPDF", {"printBackground": True})["data"]))
        cdp.detach()

    def _capturar(self, contexto, destino, cap, imprimir: bool = True) -> bool:
        """Guarda el PDF si ya llegó como descarga, como respuesta de la página o en una pestaña nueva."""
        if cap["descargas"]:
            cap["descargas"][-1].save_as(str(destino))
            return True
        for r in reversed(cap["pdfs"]):
            try:
                cuerpo = r.body()
            except Exception:
                continue
            if cuerpo[:4] == b"%PDF":
                destino.write_bytes(cuerpo)
                return True
        if cap["pestanas"]:
            nueva = cap["pestanas"][-1]
            try:
                nueva.wait_for_load_state("load", timeout=15000)
                nueva.wait_for_timeout(800)
            except Exception:
                pass
            if cap["descargas"]:      # la pestaña nueva era el PDF y se convirtió en descarga
                cap["descargas"][-1].save_as(str(destino))
                return True
            if nueva.is_closed():
                cap["pestanas"].pop()
                return False
            if nueva.url.startswith("http"):
                try:
                    r = contexto.request.get(nueva.url)
                    if r.body()[:4] == b"%PDF":
                        destino.write_bytes(r.body())
                        return True
                except Exception:
                    pass
            if not imprimir:
                return False
            self._pdf(contexto, nueva, destino)
            return True
        return False

    def _resultado(self, contexto, pagina, sitio, paso, cap) -> bool:
        """Espera el certificado: un PDF (descarga, respuesta o pestaña nueva) o, si la entidad
        muestra el resultado en pantalla, el texto "exito" (expresión regular); en ese caso
        guarda la página como PDF. Sin "exito" definido, al cumplirse la espera guarda la página,
        salvo que el paso diga "solo_pdf" (solo vale un PDF entregado por la entidad)."""
        destino = self._destino(sitio)
        exito = re.compile(paso["exito"], re.I) if paso.get("exito") else None
        limite = time.time() + paso.get("espera", 40)
        listo = False
        while time.time() < limite and not listo:
            try:
                if self._capturar(contexto, destino, cap):
                    listo = True
                elif exito and exito.search(pagina.locator("body").inner_text(timeout=5000)):
                    pagina.wait_for_timeout(1500)
                    self._pdf(contexto, pagina, destino)
                    listo = True
            except Exception:
                pass  # la página puede estar cambiando; se vuelve a intentar
            if not listo:
                pagina.wait_for_timeout(700)  # también procesa los eventos del navegador
        if not listo and exito is None and not paso.get("solo_pdf"):
            self._pdf(contexto, pagina, destino)
            listo = True
        if listo:
            self.eventos.put(Evento("listo", sitio["nombre"], ruta=str(destino)))
        return listo

    def _asistir(self, contexto, sitio) -> bool:
        """Con ventana visible: el robot no pudo terminar, así que la persona termina en la
        ventana (los datos ya están escritos). El robot guarda el certificado cuando llega un
        PDF, cuando la página muestra el resultado, o cuando la persona oprime "Guardar"."""
        pagina, cap = self._pagina, self._cap
        if pagina is None or cap is None or pagina.is_closed() or not pagina.url.startswith("http"):
            return False
        nombre, destino = sitio["nombre"], self._destino(sitio)
        final = next((p for p in sitio["pasos"] if p["accion"] == "descargar"), {})
        exito = re.compile(final["exito"], re.I) if final.get("exito") else None
        while not self.respuestas.empty():   # respuestas viejas no cuentan
            self.respuestas.get_nowait()
        try:
            pagina.bring_to_front()
        except Exception:
            pass
        self.eventos.put(Evento("asistir", nombre, texto="No se pudo terminar en automático. Termine usted en la ventana de Chrome "
                                "(sus datos ya están escritos). Cuando vea el certificado o el resultado en esa ventana, "
                                "oprima aquí «Guardar lo que se ve»."))
        limite = time.time() + TIEMPO_ASISTIR
        while time.time() < limite:
            abiertas = [p for p in contexto.pages if not p.is_closed()]
            if not abiertas:
                return False   # la persona cerró la ventana
            actual = abiertas[-1]
            try:
                orden = self.respuestas.get_nowait().strip()
            except queue.Empty:
                orden = ""
            try:
                if orden == "omitir":
                    return False
                if self._capturar(contexto, destino, cap, imprimir=False):
                    break
                if orden == "guardar" or (exito and exito.search(actual.locator("body").inner_text(timeout=3000))):
                    actual.wait_for_timeout(1000)
                    self._pdf(contexto, actual, destino)
                    break
            except Exception:
                pass   # la página puede estar cambiando; se vuelve a intentar
            actual.wait_for_timeout(700)
        else:
            return False
        self.eventos.put(Evento("listo", nombre, ruta=str(destino)))
        return True

    def _reescribir(self, pagina):
        """Algunas páginas vacían los campos al terminar de cargar: vuelve a escribir lo que se borró."""
        for selector, valor in self._escritos:
            try:
                campo = pagina.locator(selector).first
                if campo.input_value(timeout=2000).strip() != valor:
                    campo.fill(valor)
            except Exception:
                pass

    def _token_captcha(self, pagina) -> bool:
        try:
            return bool(pagina.evaluate(
                "() => { const t = document.querySelector('textarea[name=\"g-recaptcha-response\"], #g-recaptcha-response');"
                " return !!(t && t.value && t.value.length > 20); }"))
        except Exception:
            return False

    def _ya_avanzo(self, pagina, inicio_url) -> bool:
        """La persona pudo oprimir el botón ella misma: ya hay PDF o la página cambió."""
        cap = self._cap or {}
        if cap.get("descargas") or cap.get("pdfs") or cap.get("pestanas"):
            return True
        try:
            return pagina.is_closed() or pagina.url != inicio_url
        except Exception:
            return True

    def _relevo(self, pagina, paso, nombre, pendientes=()) -> bool:
        inicio_url = pagina.url
        try:
            pagina.locator(paso["zona"]).first.scroll_into_view_if_needed(timeout=20000)
        except Exception:
            pass
        pagina.wait_for_timeout(1000)
        limite = time.time() + paso.get("espera", 600)
        if self.visible:
            try:
                pagina.bring_to_front()
            except Exception:
                pass
            if pendientes:
                texto = ("Vaya a la ventana de Chrome que abrió el aplicativo (ya tiene sus datos escritos). Primero "
                         + "; después ".join(pendientes) + " y por último marque \"No soy un robot\". "
                         "No oprima nada más: el aplicativo continúa solo.")
            else:
                texto = ("Vaya a la ventana de Chrome que abrió el aplicativo (ya tiene sus datos escritos) "
                         "y marque \"No soy un robot\". No oprima nada más: el aplicativo continúa solo.")
            pagina.wait_for_timeout(1500)
            self._reescribir(pagina)
            self.eventos.put(Evento("usuario", nombre, texto=texto))
            while time.time() < limite:
                if self._ya_avanzo(pagina, inicio_url):
                    return True
                if self._token_captcha(pagina):
                    if pendientes:   # margen por si la persona marca las casillas en otro orden
                        pagina.wait_for_timeout(5000)
                    self._reescribir(pagina)
                    return True
                pagina.wait_for_timeout(700)
            return False
        mensaje = paso.get("mensaje", "Haga clic en la casilla \"No soy un robot\". Si aparecen imágenes, márquelas aquí mismo.")
        self._reescribir(pagina)
        self._publicar(pagina.screenshot())
        self.eventos.put(Evento("relevo", nombre, texto=mensaje))
        ultima, clics = time.time(), 0
        try:
            while time.time() < limite:
                if self._ya_avanzo(pagina, inicio_url):
                    return True
                if self._token_captcha(pagina):
                    self._reescribir(pagina)
                    return True
                try:
                    respuesta = self.respuestas.get(timeout=0.15).strip()
                except queue.Empty:
                    respuesta = ""
                if respuesta and respuesta != "refrescar":
                    try:
                        x, y = (float(v) for v in respuesta.split(","))
                        pagina.mouse.click(x, y)
                        clics += 1
                        pagina.wait_for_timeout(250)
                        if clics <= 30:   # registro de los primeros clics, para revisar si algo falla
                            self._guardar_clic(nombre, clics, x, y, pagina)
                    except ValueError:
                        pass
                if respuesta or time.time() - ultima > INTERVALO_IMAGEN:   # imagen nueva tras cada clic y varias veces por segundo
                    try:
                        self._publicar(pagina.screenshot())
                    except Exception:
                        pass
                    ultima = time.time()
            return False
        finally:
            self._publicar(None)

    def _publicar(self, imagen):
        if self.vista.get("publicar"):
            try:
                self.vista["publicar"](imagen)
            except Exception:
                pass

    def _guardar_clic(self, nombre, n, x, y, pagina):
        """Guarda la página tal como quedó tras el clic n, con una marca donde cayó (carpeta _diagnostico)."""
        try:
            carpeta = self.carpeta / "_diagnostico"
            carpeta.mkdir(exist_ok=True)
            pagina.evaluate("([x, y]) => { const d = document.createElement('div'); d.id = '_marca_clic';"
                            " d.style.cssText = `position:fixed;left:${x}px;top:${y}px;width:16px;height:16px;border:3px solid red;"
                            "border-radius:50%;transform:translate(-50%,-50%);z-index:999999;pointer-events:none`;"
                            " document.body.appendChild(d); }", [x, y])
            (carpeta / f"clic_{_plano(nombre)[:12]}_{n:02d}.png").write_bytes(pagina.screenshot())
            pagina.evaluate("() => { const d = document.getElementById('_marca_clic'); if (d) d.remove(); }")
        except Exception:
            pass


# Avisos de "cargando" que algunas páginas ponen encima de todo (p. ej. #pb_loader en inhabilidades).
_CAPA_CARGANDO = """() => [...document.querySelectorAll('body *')].filter(e => {
    const s = getComputedStyle(e);
    return ['fixed', 'absolute'].includes(s.position) && s.display !== 'none' && s.visibility !== 'hidden'
        && parseFloat(s.opacity) > 0.1 && e.offsetWidth > innerWidth * 0.5 && e.offsetHeight > innerHeight * 0.5
        && (e.innerText || '').trim().length < 40
        && (/load|spin|cargando/i.test(e.id + ' ' + e.className) || e.querySelector('svg, .spinner, [class*=spin]'));
})"""


def _sin_cargando(pagina):
    """Antes de guardar la página como PDF: espera a que termine de cargar y a que se quite
    el aviso de "cargando" que algunas páginas ponen encima (si no, el PDF sale en blanco con
    un círculo). Si el aviso sigue ahí, se oculta solo para la copia."""
    try:
        pagina.wait_for_load_state("load", timeout=15000)
    except Exception:
        pass
    limite = time.time() + 12
    try:
        while time.time() < limite and pagina.evaluate("(" + _CAPA_CARGANDO + ")().length"):
            pagina.wait_for_timeout(400)
        pagina.evaluate("(" + _CAPA_CARGANDO + ")().forEach(e => e.style.setProperty('display', 'none', 'important'))")
        pagina.wait_for_timeout(300)
    except Exception:
        pass


def _plano(texto: str) -> str:
    """Minúsculas y sin tildes, para comparar textos de opciones."""
    return "".join(c for c in unicodedata.normalize("NFKD", texto.lower()) if not unicodedata.combining(c)).strip()


ARGS = ["--window-size=1100,950", "--window-position=60,20"]


def abrir_chrome(p, perfil: str, visible: bool):
    """Abre Chrome instalado o el Chromium de Playwright
    con un perfil temporal y vacío. En ese perfil los PDF se descargan en lugar de abrirse en el
    visor de Chrome, para que el robot pueda guardarlos."""
    carpeta = Path(perfil) / "Default"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "Preferences").write_text(json.dumps({"plugins": {"always_open_pdf_externally": True}}), encoding="utf-8")
    con_ventana = visible or bool(os.environ.get("ROBOT_CON_VENTANA"))   # ventana en el computador que presta el servicio
    args = list(ARGS)
    if con_ventana and not visible and os.environ.get("VENTANA_OCULTA"):
        # En modo servidor la ventana se abre fuera de la pantalla para no estorbar a quien use ese computador.
        args = [a for a in args if not a.startswith("--window-position")] + ["--window-position=-2400,-2400"]
    opciones = dict(headless=not con_ventana, accept_downloads=True, locale="es-CO", args=args)
    if visible:   # la persona trabaja en la ventana real de Chrome
        opciones["no_viewport"] = True
    else:
        opciones["viewport"] = {"width": VENTANA[0], "height": VENTANA[1]}
    ruta = os.environ.get("CHROME_PATH")
    if ruta:
        return p.chromium.launch_persistent_context(perfil, executable_path=ruta, **opciones)
    try:
        return p.chromium.launch_persistent_context(perfil, channel="chrome", **opciones)
    except Exception:
        # En Streamlit Cloud no suele haber Chrome del sistema: instala el Chromium
        # emparejado con Playwright y vuelve a intentar con el navegador incluido.
        preparar_chromium(p)
        return p.chromium.launch_persistent_context(perfil, **opciones)


def abrir_navegador(p, headless: bool = True):
    """Navegador sin perfil, para diagnostico.py."""
    ruta = os.environ.get("CHROME_PATH")
    if ruta:
        return p.chromium.launch(headless=headless, executable_path=ruta, args=ARGS)
    try:
        return p.chromium.launch(headless=headless, channel="chrome", args=ARGS)
    except Exception:
        return p.chromium.launch(headless=headless, args=ARGS)