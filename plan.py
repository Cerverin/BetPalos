"""Decide cada día a qué horas se vuelven a leer las cuotas, sin pasar del cupo gratis de OddsPapi.
Cada lectura va unos 75 minutos antes de los partidos que más interesan: las alineaciones ya están saliendo y hay más mercados."""
import datetime as dt
import fuentes as F

ANTES = dt.timedelta(minutes=75)
ALCANCE = dt.timedelta(hours=3, minutes=30)   # partidos que se benefician de una lectura
MINIMO = 3.0                                  # interés por consulta para que merezca la pena
RESERVA = 6                                   # consultas del mes que no se tocan, para poder terminar una lectura
LIGA = {"Champions League": 6, "LaLiga": 5, "Premier League": 5, "Copa del Rey": 4, "Europa League": 4, "Nations League": 4, "NFL": 3, "NCAA (bowls)": 1.5, "Eurocup": 1.5,
        "Serie A": 3, "Bundesliga": 3, "Ligue 1": 2.5, "Euroliga": 2.5, "Liga ACB": 2.5, "Conference League": 2.5, "NBA": 2}
CLUBES = ("real madrid", "barcelona", "ath madrid", "atletico madrid", "liverpool", "arsenal", "man city", "man united", "manchester", "chelsea",
          "bayern", "dortmund", "psg", "paris sg", "paris saint germain", "inter", "milan", "juventus", "napoli", "tottenham")
# lunes a domingo: cuánto fútbol y baloncesto suele haber. Sirve para guardar consultas para los días fuertes.
SEMANA = (0.7, 1.1, 1.2, 1.0, 0.8, 1.7, 1.6)


def interes(p):
    v = LIGA.get(p["liga"], 1) * (1.3 if p["deporte"] == "futbol" else 1)   # el fútbol, primero
    if p["deporte"] != "nfl":
        n = sum(any(f" {c} " in f" {F.llano(p[l])} " for c in CLUBES) for l in ("local", "visit"))
        v *= (1, 1.5, 2.2)[n]
    return v


def fin_del_dia(ahora):
    d = ahora.date() + dt.timedelta(days=ahora.hour >= 6)
    return dt.datetime.combine(d, dt.time(6), F.MADRID)   # la NBA de madrugada es de hoy


def presupuesto(quedan, partidos, ahora):
    """Parte del cupo del mes que le toca a hoy: más cuando hay muchos partidos o son importantes."""
    fin = (ahora.date().replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    otros = sum(SEMANA[(ahora.date() + dt.timedelta(days=i)).weekday()] for i in range(1, (fin - ahora.date()).days))
    hoy = sum(interes(p) for p in partidos if ahora < p["hora"] < fin_del_dia(ahora))
    peso = min(2.5, max(0.3, hoy / 25))   # 25: un día normal
    return int(max(0, quedan - RESERVA) * peso / (peso + otros))


def planifica(partidos, coste, leido, ahora, cupo):
    """Horas de lectura para lo que queda de día. coste y leido van por grupo de ligas (gid)."""
    ps = [p for p in partidos if p.get("gid") and ahora < p["hora"] < fin_del_dia(ahora)]
    noche = fin_del_dia(ahora) - dt.timedelta(hours=6, minutes=45)   # 23:15
    leido = {g: [t] for g, t in leido.items()}
    out = []
    while True:
        mejor = None
        for g in {p["gid"] for p in ps}:
            suyos = [p for p in ps if p["gid"] == g]
            for ini in {p["hora"] for p in suyos}:
                t = min(ini - ANTES, noche)   # de madrugada no se actualiza: la NBA se lee antes de acostarse
                if t < ahora + dt.timedelta(minutes=45) or coste[g] > cupo:
                    continue
                cubre = [p for p in suyos if t < p["hora"] <= t + ALCANCE or t == noche <= p["hora"]]
                # un partido gana según lo vieja que estaría su cuota sin esta lectura: a partir de 6 horas, del todo
                v = 0
                for p in cubre:
                    previa = max((x for x in leido.get(g, []) if x < p["hora"]), default=None)
                    edad = 6 if previa is None else max(0, (t - previa).total_seconds() / 3600)
                    v += interes(p) * min(1, edad / 6)
                if v / coste[g] >= MINIMO and (mejor is None or v / coste[g] > mejor[0]):
                    mejor = (v / coste[g], t, g, max(cubre, key=interes), len(cubre))
        if not mejor:
            break
        _, t, g, p, n = mejor
        leido.setdefault(g, []).append(t); cupo -= coste[g]
        out.append({"hora": t.isoformat(timespec="minutes"), "gid": g, "por": f"{p['local']} – {p['visit']}", "n": n})
    # bajas, alineaciones y titulares no gastan cupo: siempre hay un repaso por la tarde
    tarde = dt.datetime.combine(ahora.date(), dt.time(17), F.MADRID)
    if ahora < tarde and ps and not any(abs(dt.datetime.fromisoformat(x["hora"]) - tarde) < dt.timedelta(hours=1, minutes=30) for x in out):
        out.append({"hora": tarde.isoformat(timespec="minutes"), "gid": None, "por": "", "n": 0})
    return sorted(out, key=lambda x: x["hora"])


def toca(estado, ahora):
    """Qué hay que hacer en esta pasada: "todo", una lista de lecturas pendientes o nada."""
    if estado.get("dia") != ahora.date().isoformat() and ahora.hour >= 8:
        return "todo"
    return [x for x in estado.get("plan", []) if not x.get("hecha") and dt.datetime.fromisoformat(x["hora"]) <= ahora]
