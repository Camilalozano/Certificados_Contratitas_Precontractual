"""
Configuración de las páginas donde se obtienen los certificados.
Campos revisados contra las páginas reales el 18/11/2026.

Hay tres modos:
  modo "robot":  el robot abre la página, escribe los datos, le muestra a la persona la
                 pregunta de verificación (si la hay) y guarda el PDF.
  modo "relevo": la página usa "No soy un robot" de Google. Con iniciar.bat el robot escribe
                 todo y la persona solo marca la casilla en la ventana de Chrome que abre el
                 robot. Con iniciar_servidor.bat (por enlace) la casilla no se puede pasar a
                 otra pantalla: la página se trata como "manual" (usa "pasos_manual").
  modo "manual": lo obtiene la persona en la página de la entidad y adjunta el PDF.

Pasos:
  ir               abre una dirección web                          {"url"}
  clic             oprime un botón, enlace o casilla. Varios candidatos separados por "||".
                   Con "opcional", si no se logra se le pide a la persona
                   ("aviso") junto con el captcha                 {"selector", "opcional", "aviso"}
  seleccionar      elige una opción de una lista (por valor o texto) {"selector", "valor"}
  escribir         escribe en un campo ("teclear": tecla por tecla) {"selector", "valor"}
  fecha_calendario escribe una fecha en un campo con calendario desplegable {"selector", "valor"}
  esperar          espera a que aparezca un elemento               {"selector", "espera"}
  captcha_pregunta muestra a la persona la pregunta de la página y escribe su respuesta
                   {"pregunta", "campo"}
  captcha_imagen   igual, con un código en imagen                  {"imagen", "campo"}
  relevo_captcha   muestra la página como imagen para que la persona haga clic en
                   "No soy un robot"                               {"zona", "mensaje", "espera"}
  descargar        oprime el botón (si se indica) y guarda el certificado: un PDF que entrega
                   la página o, si el resultado sale en pantalla, la página cuando aparece
                   el texto "exito" (expresión regular). Con "solo_pdf" solo vale un PDF
                   entregado por la entidad                        {"selector", "exito", "espera"}

Valores disponibles: {numero}, {tipo}, {fecha_expedicion}, {entidad}, {nit}.
{tipo} se traduce con "tipos" (valor interno de la lista en cada página).
"""

# Carpeta donde queda una copia de cada certificado (una subcarpeta por documento).
# Se crea junto a app.py; se puede cambiar por una ruta de red.
CARPETA_SALIDA = "descargas"

# Datos de la entidad que consulta (los pide el certificado de inhabilidades).
ENTIDAD = {
    # La página de inhabilidades acepta máximo 50 caracteres en el nombre.
    "nombre": "Agencia Atenea",
    "nit": "901508361-4",  # NIT 901.508.361-4 según pólizas publicadas en Colombia Compra; confirmar con Contratación
}

# Botón "Descargar" de la Procuraduría (puede ser un enlace, un botón o una imagen).
BOTON_DESCARGAR = ('a:has-text("Descargar"), button:has-text("Descargar"), input[value*="escargar"], '
                   'input[type="image"][alt*="escargar"], input[type="image"][src*="escargar"], '
                   'img[alt*="escargar"], img[src*="escargar"], [id*="escargar"]')

SITIOS = [
    {
        "clave": "procuraduria",
        "nombre": "Antecedentes disciplinarios (Procuraduría)",
        "modo": "robot",
        "tipos": {"CC": "1", "CE": "5", "PPT": "10"},
        "url": "https://apps.procuraduria.gov.co/webcert/inicio.aspx?tpo=2",
        "pasos_manual": [
            "Abrir la página con el botón de abajo. Elegir el tipo de documento y pegar el número.",
            "Responder la pregunta de seguridad y oprimir Generar; luego oprimir Descargar.",
            "Adjuntar aquí el PDF descargado.",
        ],
        "intentos_captcha": 3,
        "pasos": [
            # inicio.aspx?tpo=2 lleva a "Generación de antecedentes" (certificado ordinario en PDF).
            # Con tpo=1 es solo la consulta en pantalla, sin certificado.
            {"accion": "ir", "url": "https://apps.procuraduria.gov.co/webcert/inicio.aspx?tpo=2"},
            {"accion": "seleccionar", "selector": "#ddlTipoID", "valor": "{tipo}"},
            {"accion": "escribir", "selector": "#txtNumID", "valor": "{numero}"},
            # El portal puede presentar pregunta escrita o reCAPTCHA, según la sesión.
            # La app detecta la variante y solicita respuesta o clic humano desde Streamlit.
            {"accion": "captcha_adaptable", "pregunta": "#lblPregunta", "campo": "#txtRespuestaPregunta",
             "zona": "iframe[src*='recaptcha/api2/anchor']", "espera": 600,
             "mensaje": "Marque la casilla \"No soy un robot\". Si aparecen imágenes, complételas aquí mismo; el aplicativo continuará al verificar."},
            # "Generar" lleva a la página "Descargue su certificado" (verpdf.aspx). Si la respuesta
            # no es correcta, esa página no aparece y se pregunta de nuevo.
            {"accion": "clic", "selector": "#btnExportar"},
            {"accion": "esperar", "selector": BOTON_DESCARGAR, "espera": 40},
            # El botón "Descargar" entrega el PDF.
            {"accion": "descargar", "selector": BOTON_DESCARGAR, "solo_pdf": True, "espera": 45},
        ],
    },
    {
        "clave": "rnmc",
        "nombre": "Medidas correctivas (Policía, RNMC)",
        "modo": "robot",
        "tipos": {"CC": "55", "CE": "57"},
        "url": "https://srvcnpc.policia.gov.co/PSC/frm_cnp_consulta.aspx",
        "pasos_manual": [
            "Abrir la página con el botón de abajo. Elegir el tipo de documento, pegar el número y escribir la fecha de expedición (día/mes/año).",
            "Oprimir Consultar y esperar el resultado.",
            "Guardar el resultado como PDF (en el navegador: Imprimir, Guardar como PDF) y adjuntarlo aquí.",
        ],
        "formato_fecha": "%d/%m/%Y",
        "pasos": [
            {"accion": "ir", "url": "https://srvcnpc.policia.gov.co/PSC/frm_cnp_consulta.aspx"},
            {"accion": "seleccionar", "selector": "#ctl00_ContentPlaceHolder3_ddlTipoDoc", "valor": "{tipo}"},
            # Al elegir el tipo, la página se actualiza y aparece el campo de la fecha.
            {"accion": "esperar", "selector": "#txtFechaexp", "espera": 25},
            {"accion": "escribir", "selector": "#ctl00_ContentPlaceHolder3_txtExpediente", "valor": "{numero}"},
            {"accion": "escribir", "selector": "#txtFechaexp", "valor": "{fecha_expedicion}", "teclear": True},
            # La página muestra "El sistema está procesando su solicitud" y puede tardar.
            {"accion": "descargar", "selector": "#ctl00_ContentPlaceHolder3_btnConsultar2",
             "exito": r"medidas correctivas pendientes|no tiene medidas|tiene medidas correctivas", "espera": 120},
        ],
    },
    {
        "clave": "contraloria",
        "nombre": "Antecedentes fiscales (Contraloría)",
        # Con iniciar.bat el robot escribe los datos y la persona solo marca "No soy un robot" en la
        # ventana de Chrome. Con iniciar_servidor.bat (por enlace) la casilla de Google no se puede
        # pasar a otra pantalla, así que la página queda guiada (pasos_manual).
        "modo": "relevo",
        "url": "https://cfiscal.contraloria.gov.co/Certificados/CertificadoPersonaNatural.aspx",
        "pasos_manual": [
            "Abrir la página con el botón de abajo. Elegir el tipo de documento y pegar el número.",
            "Marcar \"No soy un robot\" y oprimir Buscar.",
            "Descargar el certificado en PDF y adjuntarlo aquí.",
        ],
        "tipos": {"CC": "CC", "CE": "CE", "PPT": "PPT"},
        "pasos": [
            {"accion": "ir", "url": "https://cfiscal.contraloria.gov.co/Certificados/CertificadoPersonaNatural.aspx"},
            {"accion": "seleccionar", "selector": "#ddlTipoDocumento", "valor": "{tipo}"},
            {"accion": "escribir", "selector": "#txtNumeroDocumento", "valor": "{numero}"},
            {"accion": "relevo_captcha", "zona": "iframe[src*='recaptcha/api2/anchor']", "espera": 600,
             "mensaje": "Haga clic en la casilla \"No soy un robot\". Si aparecen imágenes para marcar, márquelas aquí mismo y oprima el botón de verificar."},
            {"accion": "descargar", "selector": "#btnBuscar",
             "exito": r"certificado de antecedentes fiscales|c[oó]digo de verificaci[oó]n", "espera": 60},
        ],
    },
    {
        "clave": "inhabilidades",
        "nombre": "Inhabilidades por delitos sexuales contra menores (Policía)",
        "modo": "relevo",   # igual que Contraloría
        "url": "https://inhabilidades.policia.gov.co:8080/consulta",
        "pasos_manual": [
            "Abrir la página con el botón de abajo. Elegir el tipo de documento, pegar el número y escribir la fecha de expedición (día/mes/año).",
            "En nombre de la empresa escribir: {entidad}. En NIT: {nit}.",
            "Aceptar las condiciones, marcar \"No soy un robot\" y oprimir Consultar.",
            "Guardar el resultado como PDF (en el navegador: Imprimir, Guardar como PDF) y adjuntarlo aquí.",
        ],
        "tipos": {"CC": "CC", "CE": "CX"},
        "formato_fecha": "%d/%m/%Y",
        "pasos": [
            {"accion": "ir", "url": "https://inhabilidades.policia.gov.co:8080/consulta"},
            {"accion": "seleccionar", "selector": "#tipo", "valor": "{tipo}"},
            {"accion": "escribir", "selector": "#nuip", "valor": "{numero}"},
            {"accion": "escribir", "selector": "#fechaExpNuip", "valor": "{fecha_expedicion}"},
            {"accion": "escribir", "selector": "#nombreEmpresa", "valor": "{entidad}"},
            {"accion": "escribir", "selector": "#nitEmpresa", "valor": "{nit}"},
            # La casilla "Acepto los términos" tiene estilo propio: se prueban varias formas de marcarla.
            # Si ninguna funciona, se le pide a la persona junto con "No soy un robot".
            {"accion": "clic", "opcional": True, "aviso": "marque la casilla \"Acepto los términos de uso\"",
             "selector": "#cbCondiciones || label[for='cbCondiciones'] || #cbCondiciones-input || "
                         "[id*='cbCondiciones'] input || label:has-text('Acepto los términos')"},
            {"accion": "relevo_captcha", "zona": "iframe[src*='recaptcha/api2/anchor']", "espera": 600,
             "mensaje": "Haga clic en la casilla \"No soy un robot\". Si aparecen imágenes para marcar, márquelas aquí mismo y oprima el botón de verificar."},
            {"accion": "descargar", "selector": "#btnConsultar", "exito": r"registra inhabilidad", "espera": 60},
        ],
    },
    {
        "clave": "policia",
        "nombre": "Antecedentes judiciales (Policía)",
        # Con iniciar.bat el robot acepta los términos, elige el tipo de documento y escribe el número;
        # la persona marca "No soy un robot" en la ventana de Chrome. Los términos de la página dicen que
        # la consulta la hace el titular para fines personales: aquí la hace el titular en su computador.
        # Por enlace (iniciar_servidor.bat) queda guiada, como Contraloría.
        "modo": "relevo",
        "tipos": {"CC": "cc", "CE": "cx"},
        "pasos": [
            {"accion": "ir", "url": "https://antecedentes.policia.gov.co:7005/WebJudicial/"},
            {"accion": "clic", "selector": "label[for='aceptaOption:0'] || [id='aceptaOption:0'] || #aceptaOption input"},
            {"accion": "clic", "selector": "#continuarBtn"},
            # Se espera a que la página termine de cargar (incluida la casilla de Google) antes de escribir,
            # porque al cargar puede vaciar los campos.
            {"accion": "esperar", "selector": "#cedulaInput", "espera": 30},
            {"accion": "esperar", "selector": "iframe[src*='recaptcha/api2/anchor']", "espera": 30},
            {"accion": "seleccionar", "selector": "#cedulaTipo", "valor": "{tipo}"},
            {"accion": "escribir", "selector": "#cedulaInput", "valor": "{numero}"},
            {"accion": "relevo_captcha", "zona": "iframe[src*='recaptcha/api2/anchor']", "espera": 600,
             "mensaje": "Haga clic en la casilla \"No soy un robot\". Si aparecen imágenes para marcar, márquelas aquí mismo y oprima el botón de verificar."},
            # El resultado sale en pantalla; se guarda la página como PDF.
            {"accion": "descargar", "selector": "button[type='submit']:has-text('Consultar') || #formAntecedentes button[type='submit']",
             "exito": r"asuntos pendientes|autoridades judiciales|antecedentes judiciales", "espera": 90},
        ],
        "url": "https://antecedentes.policia.gov.co:7005/WebJudicial/",
        "pasos_manual": [
            "Abrir la página con el botón de abajo, marcar \"Acepto\" y oprimir Enviar.",
            "Pegar el número de documento, marcar \"No soy un robot\" y consultar.",
            "Guardar el resultado como PDF (en el navegador: Imprimir, Guardar como PDF) y adjuntarlo aquí.",
        ],
    },
    {
        "clave": "personeria",
        "nombre": "Antecedentes disciplinarios (Personería de Bogotá)",
        # Sin captcha: el robot escribe los datos y descarga el certificado.
        "modo": "robot",
        "url": "https://antecedentes.personeriabogota.gov.co/expedicion-antecedentes",
        "pasos_manual": [
            "Abrir la página con el botón de abajo. Elegir el tipo de documento, pegar el número y elegir la fecha de expedición en el calendario.",
            "Oprimir Enviar datos y, en \"Certificado ordinario\", oprimir Descargar.",
            "Adjuntar aquí el PDF descargado.",
        ],
        "tipos": {"CC": "1", "CE": "2", "PPT": "11"},
        "formato_fecha": "%d/%m/%Y",
        "pasos": [
            {"accion": "ir", "url": "https://antecedentes.personeriabogota.gov.co/expedicion-antecedentes"},
            {"accion": "seleccionar", "selector": "#tipo_documento", "valor": "{tipo}"},
            {"accion": "escribir", "selector": "#documento", "valor": "{numero}"},
            {"accion": "fecha_calendario", "selector": "#fecha_expedicion", "valor": "{fecha_expedicion}"},
            {"accion": "clic", "selector": "button.boton-envio:has-text('Enviar datos')"},
            # Sale "Certificado ordinario" y "Certificado especial", cada uno con su botón Descargar.
            # Para contratar se usa el ordinario. La encuesta de abajo es opcional.
            {"accion": "esperar", "selector": "button[wire\\:click*='Ordinario']", "espera": 40},
            {"accion": "descargar",
             "selector": "button[wire\\:click*='Ordinario'] || button:has-text('Descargar') >> nth=0",
             "solo_pdf": True, "espera": 45},
        ],
    },
    {
        "clave": "redam",
        "nombre": "Deudores alimentarios morosos (REDAM)",
        # Manual: se obtiene con la cuenta personal de la Carpeta Ciudadana Digital.
        "modo": "manual",
        "url": "https://carpetaciudadana.and.gov.co/",
        "pasos_manual": [
            "Abrir la Carpeta Ciudadana Digital con el botón de abajo y oprimir Iniciar sesión.",
            "Ingresar con el número de documento (se puede pegar) y buscar \"Consulta del Certificado de deudores alimentarios morosos REDAM\".",
            "Descargar el PDF y adjuntarlo aquí.",
        ],
    },
]