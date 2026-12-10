# Certificados_Contratitas_Precontractual

Aplicativo Streamlit de la Agencia Atenea para orientar y automatizar la obtención de certificados de antecedentes requeridos en la etapa precontractual de contratistas.

## Funcionalidades

- Recibe tipo y número de documento, fecha de expedición y autorización de consulta.
- Automatiza consultas en los portales configurados en [sitios.py](sitios.py).
- Permite interacción humana cuando un portal solicita pregunta de seguridad o CAPTCHA.
- Permite adjuntar certificados obtenidos manualmente y descargarlos individualmente o en un ZIP.
- Guarda temporalmente los archivos de una consulta en `descargas/`; la aplicación limpia las consultas previas y elimina los datos temporales después de tres horas.

## Archivos principales

- `app.py`: interfaz Streamlit y flujo de consulta.
- `robot.py`: automatización del navegador con Playwright.
- `vista.py` y `vista_robot/index.html`: componente de vista de página y captura del clic de la persona.
- `sitios.py`: portales, selectores, pasos y datos institucionales.
- `diagnostico.py`: herramienta auxiliar para revisar formularios.
- `requirements.txt`: dependencias Python.

## Ejecución local

Requiere Python 3.11 o superior y Chromium para Playwright.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
streamlit run app.py
```

## Despliegue posterior en Streamlit

En Streamlit Community Cloud, selecciona este repositorio, la rama `main` y el archivo principal `app.py`. El archivo `packages.txt` instala las bibliotecas Linux que necesita Chromium. La primera vez que alguien inicia una consulta automatizada, si el servidor no tiene Chrome instalado, la aplicación descarga el Chromium compatible; esto puede demorar varios minutos. Playwright está fijado en la versión 1.60.0 porque Community Cloud usa Debian 11 y Playwright dejó de dar soporte a Debian 11 desde la versión 1.61.

La aplicación queda accesible para cualquier persona con el enlace. Como procesa documentos de identidad y fecha de expedición, comparte el enlace solo con las personas autorizadas y prueba el flujo en el entorno desplegado antes de usarlo con contratistas. La automatización también depende del acceso de red a portales externos; cambios en esos sitios pueden requerir actualizar selectores y pasos en `sitios.py`. No se incluye configuración de secretos porque la versión recibida no usa credenciales externas.

## Privacidad y validaciones previas al piloto

La aplicación procesa documentos de identidad, fecha de expedición y certificados de antecedentes. El repositorio no debe almacenar documentos ni resultados de consultas. Revisa las reglas de retención y el aviso de privacidad del servicio para el entorno de despliegue.

El archivo de referencia `Pasos_por_confirmar_aplicativo_certificados.docx` deja pendientes de validación con las áreas competentes: el NIT y nombre institucional impresos en el certificado de inhabilidades, el texto de autorización para consultar antecedentes y la responsabilidad de atender cambios o fallas en los portales. Confirma estos puntos antes de un piloto con usuarios.
