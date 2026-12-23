# BetPalos

Panel web de fútbol que lee las cuotas de bet365.es, estima probabilidades y propone combinadas de cuota 2 a 4.
Se actualiza solo con GitHub Actions: por la mañana y a las horas que `plan.py` elige cada día según los partidos y el cupo, y se sirve con GitHub Pages.

- `diario.py` descarga los datos y calcula las apuestas. `validar.py` mide el acierto con los partidos ya jugados.
- `registro.py` guarda todas las recomendaciones, las resuelve (ESPN, football-data.co.uk y OddsPapi) y saca los aciertos.
- `modelo.py` tiene las estadísticas y `fuentes.py`, las descargas (football-data.co.uk y OddsPapi).
- `contexto.py` prepara la previa: onces probables y bajas (ESPN y Fantasy Premier League), árbitros (football-data.co.uk)
  y titulares (Google News). Google solo permite usar sus titulares de forma personal y no comercial.
- `web/` es la página e `independiente/`, lo que permite instalarla como app.
- La clave de OddsPapi va en el secreto `ODDSPAPI_KEY` del repositorio, nunca en el código.
- Las apuestas que guarda cada persona se quedan en su dispositivo.

Solo para mayores de 18 años. Las probabilidades son estimaciones y ninguna apuesta es segura.
