"""
Aplicativo de certificados para contratistas – Agencia Atenea.

La persona escribe su documento y su fecha de expedición una sola vez. El aplicativo
entra a las páginas de las entidades, escribe los datos y guarda los PDF; la persona
solo responde la verificación de cada página (una pregunta o un clic en "No soy un
robot"). Los certificados que la página no puede hacer en automático (por el tipo de
documento, o porque exigen la cuenta personal del titular) los obtiene la persona con
los pasos que muestra el aplicativo y los adjunta.

Ejecutar con:  streamlit run app.py
"""

import base64
import io
import os
import re
import secrets
import shutil
import time
import zipfile
from datetime import date
from pathlib import Path

import streamlit as st

import vista
from robot import VENTANA, Robot

if os.environ.get("SITIOS_PRUEBA"):
    from sitios_prueba import CARPETA_SALIDA, ENTIDAD, SITIOS  # solo para pruebas internas
else:
    from sitios import CARPETA_SALIDA, ENTIDAD, SITIOS

TIPOS = {"CC": "Cédula de ciudadanía", "CE": "Cédula de extranjería",
         "PPT": "Permiso por Protección Temporal (PPT)", "OTRO": "Otro documento"}
VISIBLE = bool(os.environ.get("ROBOT_VISIBLE"))   # iniciar.bat: trabaja en una ventana de Chrome visible
RELEVO_POR_ENLACE = bool(os.environ.get("RELEVO_POR_ENLACE"))   # iniciar_servidor.bat: la casilla se marca sobre la imagen

# Colores del Manual de identidad corporativa de Atenea
AZUL_OSCURO, AZUL, VIOLETA, CELESTE, NARANJA, NARANJA_OSCURO = "#020142", "#065094", "#5263AB", "#CBE2F0", "#EF7A45", "#E65A0F"
GRIS_TEXTO, GRIS_SUAVE, VERDE, ROJO = "#4A4E66", "#5B5F78", "#1B7F4B", "#A3201E"
LOGO = Path(__file__).parent / "vista_robot" / "logo_atenea.png"
POR_NOMBRE = {s["nombre"]: s["clave"] for s in SITIOS}


def es_manual(s: dict, tipo: str) -> bool:
    """Un certificado lo obtiene la persona cuando la página exige su gestión personal, cuando la
    casilla de Google no se puede atender en este modo, o cuando la página no acepta su tipo de
    documento (incluido "Otro documento")."""
    if s.get("modo") == "manual":
        return True
    if s.get("modo") == "relevo" and not (VISIBLE or RELEVO_POR_ENLACE):
        return True
    return tipo == "OTRO" or (s.get("tipos") is not None and tipo not in s["tipos"])


# ------------------------------------------------------------------ apariencia
st.set_page_config(page_title="Certificados para contratistas – Atenea", page_icon="📄", layout="centered")
st.markdown(f"""
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Fira+Sans:wght@400;500;600;700&family=Fira+Sans+Condensed:wght@600;700&display=swap" rel="stylesheet">
<style>
  html, body, .stApp, .stApp p, .stApp label, .stApp input, .stApp button, .stApp li {{ font-family: 'Fira Sans', Arial, sans-serif; }}
  .stApp span[data-testid="stIconMaterial"] {{ font-family: 'Material Symbols Rounded' !important; }}
  #MainMenu, footer, header[data-testid="stHeader"] {{ visibility: hidden; height: 0; }}
  .block-container {{ padding-top: 1rem; padding-bottom: 3rem; max-width: 1000px; }}
  h1, h2, h3 {{ font-family: 'Fira Sans Condensed', 'Fira Sans', Arial, sans-serif; color: {AZUL_OSCURO}; }}
  .cabecera {{ background: #FFFFFF; border-bottom: 4px solid {NARANJA_OSCURO}; padding: 14px 20px; margin: 0 -1rem 20px;
              display: flex; align-items: center; gap: 18px; flex-wrap: wrap; }}
  .cabecera img {{ height: 52px; }}
  .cabecera .titulo {{ font-family: 'Fira Sans Condensed', 'Fira Sans', Arial, sans-serif; font-size: 22px; font-weight: 700; color: {AZUL_OSCURO}; line-height: 1.15; }}
  .cabecera .sub {{ font-size: 13px; color: {GRIS_SUAVE}; }}
  .pasos {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 4px 0 18px; }}
  .pasos .p {{ display: flex; align-items: center; gap: 8px; font-size: 15px; color: {GRIS_SUAVE}; }}
  .pasos .n {{ width: 30px; height: 30px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
              font-weight: 600; font-size: 14px; border: 2px solid #9EA2B8; color: {GRIS_SUAVE}; box-sizing: border-box; }}
  .pasos .actual .n {{ background: {AZUL}; border-color: {AZUL}; color: #FFFFFF; }}
  .pasos .actual {{ color: {AZUL_OSCURO}; font-weight: 600; }}
  .pasos .hecho .n {{ background: {AZUL_OSCURO}; border-color: {AZUL_OSCURO}; color: #FFFFFF; }}
  .pasos .hecho {{ color: {AZUL_OSCURO}; }}
  .pasos .linea {{ width: 36px; height: 2px; background: #C9CCDB; }}
  .lista {{ list-style: none; margin: 0; padding: 0; }}
  .lista li {{ display: flex; gap: 12px; align-items: flex-start; padding: 10px 0; border-bottom: 1px solid #EEF0F6; }}
  .lista li:last-child {{ border-bottom: 0; }}
  .ico {{ flex: none; width: 28px; height: 28px; border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 15px; font-weight: 700; }}
  .lista .nombre {{ font-size: 15px; font-weight: 500; color: #1D1F33; }}
  .lista .estado {{ font-size: 13px; }}
  .turno {{ border: 2px solid {NARANJA_OSCURO}; border-radius: 12px; padding: 16px 18px 6px; margin: 6px 0 10px; background: #FFFFFF; }}
  .turno .etiqueta {{ display: inline-flex; align-items: center; gap: 8px; padding: 4px 12px; border-radius: 999px; background: #FDEDE4; color: #9A3A05; font-size: 14px; font-weight: 600; }}
  .turno h3 {{ margin: 10px 0 4px; font-size: 22px; }}
  .turno p {{ margin: 0 0 8px; color: {GRIS_TEXTO}; font-size: 15px; line-height: 1.45; }}
  .pie {{ margin-top: 40px; padding-top: 14px; border-top: 1px solid #E1E3EE; font-size: 12px; color: {GRIS_SUAVE}; }}
  div[data-testid="stForm"] {{ border: 1px solid #E1E3EE; border-radius: 12px; padding: 20px 22px; background: #FFFFFF; }}
</style>
""", unsafe_allow_html=True)


def cabecera():
    logo = ""
    if LOGO.exists():
        logo = f'<img src="data:image/png;base64,{base64.b64encode(LOGO.read_bytes()).decode()}" alt="Agencia Atenea">'
    st.markdown(f'<div class="cabecera">{logo}<div><div class="titulo">Certificados para contratistas</div>'
                f'<div class="sub">Agencia Atenea · Bogotá</div></div></div>', unsafe_allow_html=True)


def barra_pasos(actual: int):
    nombres = ["Sus datos", "Obtener certificados", "Descargar"]
    partes = []
    for i, n in enumerate(nombres, 1):
        clase = "hecho" if i < actual else "actual" if i == actual else ""
        marca = "✓" if i < actual else str(i)
        partes.append(f'<div class="p {clase}"><span class="n">{marca}</span><span>{n}</span></div>')
    st.markdown('<div class="pasos">' + '<div class="linea"></div>'.join(partes) + '</div>', unsafe_allow_html=True)


def fila(nombre: str, estado: str, color: str, fondo: str, icono: str, detalle: str = "") -> str:
    det = f'<div class="estado" style="color:{GRIS_SUAVE}">{detalle}</div>' if detalle else ""
    return (f'<li><span class="ico" style="background:{fondo};color:{color}">{icono}</span>'
            f'<div><div class="nombre">{nombre}</div><div class="estado" style="color:{color}">{estado}</div>{det}</div></li>')


# ----------------------------------------------------------------- estado base
ss = st.session_state
ss.setdefault("robot", None)
ss.setdefault("datos", None)       # (tipo, numero, fecha) de la consulta en curso
ss.setdefault("cert", {})          # clave -> {"estado", "texto", "ruta", "imagen"}
ss.setdefault("pregunta", None)    # pregunta de seguridad pendiente
ss.setdefault("relevo", None)      # página esperando el clic de la persona
ss.setdefault("ultimo_clic", 0)
ss.setdefault("elegidos", [s["clave"] for s in SITIOS])   # certificados que la persona pidió
ss.setdefault("automaticos", [])   # claves que hace el aplicativo en esta consulta
ss.setdefault("terminado", True)


HORAS_TEMPORAL = 3   # los PDF son temporales: se borran a las 3 horas o al consultar otro documento


def base_temporal() -> Path:
    base = Path(CARPETA_SALIDA)
    return base if base.is_absolute() else Path(__file__).parent / base


def borrar_viejas():
    """El aplicativo no guarda los certificados: borra las carpetas temporales con más de HORAS_TEMPORAL."""
    base = base_temporal()
    if not base.exists():
        return
    limite = time.time() - HORAS_TEMPORAL * 3600
    for carpeta in base.iterdir():
        try:
            if carpeta.is_dir() and carpeta.stat().st_mtime < limite:
                shutil.rmtree(carpeta, ignore_errors=True)
        except OSError:
            pass


def carpeta_de(numero: str) -> Path:
    """Carpeta temporal de esta consulta (una por persona y sesión), solo mientras la persona descarga."""
    carpeta = base_temporal() / f"{numero}_{ss.sesion}"
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


if "sesion" not in ss:   # primera vez que se abre en este navegador
    ss.sesion = secrets.token_hex(4)
    borrar_viejas()


def lanzar(sitios: list):
    """Pone al aplicativo a trabajar en los sitios indicados."""
    tipo, numero, fecha = ss.datos
    for s in sitios:
        ss.cert[s["clave"]] = {"estado": "espera", "texto": "En espera"}
    ss.pregunta, ss.relevo, ss.terminado = None, None, False
    ss.robot = Robot(tipo, numero, sitios, str(carpeta_de(numero)), fecha_expedicion=fecha, entidad=ENTIDAD,
                     visible=VISIBLE)
    ss.ultimo_clic = 0
    vista.limpiar()
    ss.robot.vista["publicar"] = lambda imagen, ruta=vista.ruta_imagen(ss.robot.vista["clave"]): vista.publicar(ruta, imagen)
    ss.robot.start()


def leer_fecha(texto: str):
    """Convierte 'dd/mm/aaaa' (también con guiones o puntos) en una fecha; None si no es válida."""
    m = re.fullmatch(r"\s*(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\s*", texto or "")
    if not m:
        return None
    try:
        f = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None
    return f if date(1950, 1, 1) <= f <= date.today() else None


def texto_pdf(datos: bytes) -> str:
    try:
        from pypdf import PdfReader
        return " ".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(datos)).pages)
    except Exception:
        return ""


def leer_eventos():
    """Pasa a la pantalla lo que reporta el aplicativo. Devuelve True si terminó."""
    robot = ss.robot
    if robot is None or ss.terminado:
        return False
    while not robot.eventos.empty():
        ev = robot.eventos.get()
        c = ss.cert.get(POR_NOMBRE.get(ev.sitio, ""), {})
        if ev.tipo == "avance":
            c.update(estado="trabajando", texto=ev.texto)
        elif ev.tipo == "captcha":
            c.update(estado="trabajando", texto="Esperando su respuesta")
            ss.pregunta = ev
        elif ev.tipo in ("usuario", "asistir"):
            c.update(estado=ev.tipo, texto=ev.texto)
        elif ev.tipo == "relevo":
            c.update(estado="trabajando", texto="Esperando su clic")
            ss.relevo = ev
        elif ev.tipo == "listo":
            c.update(estado="listo", texto="Listo", ruta=ev.ruta)
        elif ev.tipo == "error":
            if ev.sitio == "Robot":
                for k in ss.cert.values():
                    if k["estado"] in ("espera", "trabajando", "usuario", "asistir"):
                        k.update(estado="error", texto="No se pudo iniciar la consulta.", detalle=ev.texto)
            else:
                c.update(estado="error", texto="No se pudo obtener esta vez.", detalle=ev.texto, imagen=ev.imagen)
        elif ev.tipo == "fin":
            ss.terminado = True
            ss.pregunta = ss.relevo = None
            return True
    return False


# ------------------------------------------------------- zona que se refresca
@st.fragment(run_every=1)
def zona_robot():
    """Se refresca sola cada segundo: lo que el aplicativo le pide a la persona y el estado de cada
    certificado automático. El resto de la página no se mueve mientras tanto."""
    if leer_eventos():
        st.rerun()   # terminó: se refresca toda la página para habilitar la descarga
    mostrar_pregunta()
    mostrar_relevo()
    mostrar_asistir()
    mostrar_estado()


def mostrar_pregunta():
    if ss.pregunta is None:
        return
    p = ss.pregunta
    st.markdown(f'<div class="turno"><span class="etiqueta">Le toca a usted</span><h3>{p.sitio}</h3>'
                f'<p>La página hace una pregunta de seguridad. Respóndala aquí y el aplicativo continúa.</p></div>',
                unsafe_allow_html=True)
    with st.form("form_captcha", clear_on_submit=True):
        if p.imagen:
            st.image(p.imagen)
        st.write(p.texto)
        respuesta = st.text_input("Respuesta")
        if st.form_submit_button("Enviar respuesta", type="primary") and respuesta.strip():
            ss.robot.respuestas.put(respuesta)
            ss.cert[POR_NOMBRE[p.sitio]].update(estado="trabajando", texto="Generando el certificado")
            ss.pregunta = None
            st.rerun(scope="fragment")


def mostrar_relevo():
    """Vista en vivo de la página: la imagen se renueva varias veces por segundo y cada clic de la
    persona se repite en la página (ver vista.py)."""
    if ss.relevo is None:
        return
    r = ss.relevo
    st.markdown(f'<div class="turno"><span class="etiqueta">Le toca a usted</span><h3>{r.sitio}</h3>'
                f'<p>Sus datos ya están escritos. {r.texto}</p></div>', unsafe_allow_html=True)
    clic = vista.mostrar(ss.robot.vista["clave"], *VENTANA)
    if clic and clic.get("n") and clic["n"] != ss.ultimo_clic:   # el componente repite el último clic hasta que haya otro
        ss.ultimo_clic = clic["n"]
        ss.robot.respuestas.put(f"{clic['x']},{clic['y']}")


def mostrar_asistir():
    for s in SITIOS:
        c = ss.cert.get(s["clave"])
        if not c or c["estado"] not in ("usuario", "asistir"):
            continue
        st.markdown(f'<div class="turno"><span class="etiqueta">Le toca a usted</span><h3>{s["nombre"]}</h3>'
                    f'<p>{c["texto"]}</p></div>', unsafe_allow_html=True)
        if c["estado"] == "asistir":
            col1, col2 = st.columns(2)
            if col1.button("Guardar lo que se ve", key="guardar_" + s["clave"], type="primary"):
                ss.robot.respuestas.put("guardar")
                c.update(estado="trabajando", texto="Guardando el certificado")
                st.rerun(scope="fragment")
            if col2.button("Dejar este para después", key="omitir_auto_" + s["clave"]):
                ss.robot.respuestas.put("omitir")
                c.update(estado="trabajando", texto="Cerrando la ventana")
                st.rerun(scope="fragment")


def mostrar_estado():
    """Lista compacta con el estado de cada certificado que hace el aplicativo."""
    filas, errores = [], []
    for s in SITIOS:
        if s["clave"] not in ss.automaticos:
            continue
        c = ss.cert.get(s["clave"])
        if not c:
            continue
        e = c["estado"]
        if e == "listo":
            filas.append(fila(s["nombre"], "Listo", VERDE, "#E3F2E9", "✓"))
        elif e == "error":
            filas.append(fila(s["nombre"], c["texto"], ROJO, "#FBE6E6", "✕"))
            errores.append((s, c))
        elif e in ("usuario", "asistir"):
            filas.append(fila(s["nombre"], "Necesita su confirmación (arriba)", "#9A3A05", "#FDEDE4", "!"))
        elif e == "trabajando":
            filas.append(fila(s["nombre"], c["texto"] + "…", AZUL, "#E3ECF6", "⟳"))
        else:
            filas.append(fila(s["nombre"], "En espera", GRIS_SUAVE, "#EEF0F6", "·"))
    if filas:
        st.markdown('<ul class="lista">' + "".join(filas) + '</ul>', unsafe_allow_html=True)
    for s, c in errores:
        with st.expander(f"Ver detalle técnico: {s['nombre']}"):
            st.write(c.get("detalle", ""))
            if c.get("imagen"):
                st.image(c["imagen"])


# ------------------------------------------------------------- datos de entrada
cabecera()
trabajando = not ss.terminado

if ss.datos is None:
    barra_pasos(1)
    with st.form("form_datos"):
        st.markdown("### Sus datos")
        st.caption("Escríbalos una sola vez. El aplicativo los usa para llenar el formulario de cada entidad.")
        tipo = st.selectbox("Tipo de documento", list(TIPOS), format_func=TIPOS.get, key="f_tipo")
        numero = st.text_input("Número de documento (sin puntos ni espacios)", key="f_numero")
        fecha_texto = st.text_input("Fecha de expedición del documento (día/mes/año, por ejemplo 20/05/2010)", key="f_fecha")
        autoriza = st.checkbox(
            "Autorizo la consulta de mis antecedentes con el fin de adelantar mi proceso de contratación.", key="f_autoriza")
        with st.expander("Elegir cuáles certificados (por defecto, todos)"):
            elegidos = [s["nombre"] for s in SITIOS if st.checkbox(s["nombre"], value=True, key="f_elige_" + s["clave"])]
        enviar = st.form_submit_button("Obtener certificados", type="primary")

    if enviar:
        numero = numero.strip().replace(".", "").replace(" ", "")
        if not numero.isalnum():
            st.error("Escriba el número de documento sin puntos ni espacios.")
        elif (fecha := leer_fecha(fecha_texto)) is None:
            st.error("Escriba la fecha de expedición como día/mes/año, por ejemplo 20/05/2010.")
        elif not autoriza:
            st.error("Para continuar debe autorizar la consulta.")
        else:
            ss.datos = (tipo, numero, fecha)
            ss.elegidos = [s["clave"] for s in SITIOS if s["nombre"] in elegidos] or [s["clave"] for s in SITIOS]
            automaticos = [s for s in SITIOS if s["clave"] in ss.elegidos and not es_manual(s, tipo)]
            ss.automaticos = [s["clave"] for s in automaticos]
            ss.cert = {s["clave"]: {"estado": "manual", "texto": ""} for s in SITIOS
                       if s["clave"] in ss.elegidos and s["clave"] not in ss.automaticos}
            lanzar(automaticos)
            st.rerun()
    st.markdown('<div class="pie">Agencia Distrital para la Educación Superior, la Ciencia y la Tecnología – Atenea · '
                'Equipo de Transformación Digital</div>', unsafe_allow_html=True)
    st.stop()

tipo, numero, _ = ss.datos
MANUALES = [s for s in SITIOS if s["clave"] in ss.elegidos and s["clave"] not in ss.automaticos]
barra_pasos(3 if ss.terminado else 2)

# ------------------------------------------------------------------ certificados
if ss.automaticos:
    if not ss.terminado:
        st.markdown("### El aplicativo está trabajando")
        st.caption("Cuando una página necesite algo de usted, aparecerá aquí con la marca «Le toca a usted».")
    zona_robot()

if MANUALES:
    st.markdown("### Los obtiene usted y los adjunta")
    if tipo == "OTRO":
        st.caption("Con ese tipo de documento el aplicativo no puede llenar los formularios; siga los pasos de cada uno.")
for s in MANUALES:
    c = ss.cert.get(s["clave"])
    if not c:
        continue
    if c["estado"] == "listo":
        st.markdown('<ul class="lista">' + fila(s["nombre"], "Adjuntado", VERDE, "#E3F2E9", "✓") + '</ul>', unsafe_allow_html=True)
        continue
    if c["estado"] == "omitido":
        col1, col2 = st.columns([3, 1])
        col1.markdown('<ul class="lista">' + fila(s["nombre"], "No se incluye", GRIS_SUAVE, "#EEF0F6", "–") + '</ul>', unsafe_allow_html=True)
        if col2.button("Incluir", key="inc_" + s["clave"]):
            c["estado"] = "manual"
            st.rerun()
        continue
    with st.expander(s["nombre"], expanded=True):
        for i, paso in enumerate(s["pasos_manual"], 1):
            st.write(f"{i}. " + paso.replace("{entidad}", ENTIDAD["nombre"]).replace("{nit}", ENTIDAD["nit"]))
        st.write("Su número de documento, para copiar y pegar:")
        st.code(numero, language=None)
        st.link_button("Abrir la página", s["url"])
        archivo = st.file_uploader("Adjuntar el PDF", type="pdf", key="sube_" + s["clave"])
        if archivo is not None:
            datos = archivo.getvalue()
            texto = texto_pdf(datos)
            if texto and numero not in re.sub(r"[.,\s]", "", texto):
                st.error("Este PDF no corresponde al número de documento consultado. Revise el archivo.")
            else:
                ruta = carpeta_de(numero) / f"{numero}_{s['clave']}_{date.today():%Y%m%d}.pdf"
                ruta.write_bytes(datos)
                c.update(estado="listo", ruta=str(ruta))
                st.rerun()
        if st.button("Continuar sin este certificado", key="omitir_" + s["clave"]):
            c["estado"] = "omitido"
            st.rerun()

# ---------------------------------------------------------------------- cierre
if ss.terminado:
    fallidos = [s for s in SITIOS if s["clave"] in ss.automaticos and ss.cert.get(s["clave"], {}).get("estado") == "error"]
    listos = [c["ruta"] for c in ss.cert.values() if c["estado"] == "listo"]
    pendientes = [s["nombre"] for s in MANUALES if ss.cert.get(s["clave"], {}).get("estado") == "manual"]

    st.markdown("### Descarga")
    if listos:
        st.write(f"Tiene {len(listos)} de {len(ss.elegidos)} certificados. Puede descargarlos ya, aunque falten otros.")
        st.caption(f"El aplicativo no guarda copias: descárguelos ahora. Se borran al consultar otro documento "
                   f"o a las {HORAS_TEMPORAL} horas.")
        paquete = io.BytesIO()
        with zipfile.ZipFile(paquete, "w") as z:
            for ruta in listos:
                z.write(ruta, Path(ruta).name)
        st.download_button(f"Descargar todos ({len(listos)}) en un solo archivo", paquete.getvalue(),
                           file_name=f"certificados_{numero}.zip", mime="application/zip", type="primary")
        with st.expander("Descargar uno por uno"):
            for ruta in listos:
                st.download_button(Path(ruta).name, Path(ruta).read_bytes(), file_name=Path(ruta).name,
                                   mime="application/pdf", key="dl_" + Path(ruta).name)
    else:
        st.write("Todavía no hay certificados para descargar.")
    if pendientes:
        st.caption("Sin adjuntar: " + "; ".join(pendientes) + ".")

    col1, col2 = st.columns(2)
    if fallidos and col1.button(f"Intentar de nuevo los que fallaron ({len(fallidos)})"):
        lanzar(fallidos)
        st.rerun()
    if col2.button("Consultar otro documento"):
        if ss.datos:
            shutil.rmtree(carpeta_de(ss.datos[1]), ignore_errors=True)
        for k in ("robot", "datos", "cert", "pregunta", "relevo", "terminado", "elegidos", "automaticos",
                  "f_tipo", "f_numero", "f_fecha", "f_autoriza", *("f_elige_" + s["clave"] for s in SITIOS)):
            ss.pop(k, None)
        st.rerun()

st.markdown('<div class="pie">Agencia Distrital para la Educación Superior, la Ciencia y la Tecnología – Atenea · '
            'Equipo de Transformación Digital</div>', unsafe_allow_html=True)