# Tipster diario

Panel web que compara cuotas de bet365.es y winamax.es, estima probabilidades y propone combinadas de cuota 2 a 4.
Se actualiza solo una vez al día con GitHub Actions y se sirve con GitHub Pages.

- `diario.py` descarga los datos y calcula las apuestas. `validar.py` mide el acierto con los partidos ya jugados.
- `modelo.py` tiene las estadísticas y `fuentes.py`, las descargas (football-data.co.uk y OddsPapi).
- `web/` es la página e `independiente/`, lo que permite instalarla como app.
- La clave de OddsPapi va en el secreto `ODDSPAPI_KEY` del repositorio, nunca en el código.
- Las apuestas que guarda cada persona se quedan en su dispositivo.

Solo para mayores de 18 años. Las probabilidades son estimaciones y ninguna apuesta es segura.
