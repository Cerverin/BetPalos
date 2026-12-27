"""Decide cada día a qué horas se vuelven a leer las cuotas, sin pasar del cupo gratis de OddsPapi.
Las lecturas van a las horas fijas de PASADAS, que son las únicas a las que se sabe que la web se va a actualizar:
para cada partido, la última que llega antes de que empiece."""
import unicodedata, datetime as dt
from zoneinfo import ZoneInfo

PASADAS = (dt.time(12, 20), dt.time(15, 20), dt.time(19, 20))   # además de la primera, a las 8:20. Si cambian, cambia también la tarea que las lanza
ANTES = dt.timedelta(minutes=20)              # margen mínimo entre la lectura y el partido
ALCANCE = dt.timedelta(hours=4, minutes=20)   # partidos que se benefician de una lectura
MINIMO = 3.0                                  # interés por consulta para que merezca la pena
RESERVA = 6                                   # consultas del mes que no se tocan, para poder terminar una lectura
MADRID = ZoneInfo("Europe/Madrid")
CLUBES = ("real madrid", "barcelona", "ath madrid", "atletico madrid", "liverpool", "arsenal", "man city", "man united", "manchester", "chelsea",
          "bayern", "dortmund", "psg", "paris sg", "paris saint germain", "inter", "milan", "juventus", "napoli", "tottenham")
# lunes a domingo: cuánto fútbol suele haber. Sirve para guardar consultas para los días fuertes.
SEMANA = (0.7, 1.1, 1.2, 1.0, 0.8, 1.7, 1.6)


def llano(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return " ".join("".join(c if c.isalnum() else " " for c in s).split())


def interes(p):
    n = sum(any(f" {c} " in f" {llano(p[l])} " for c in CLUBES) for l in ("local", "visit"))
    return (p.get("imp", 1) / 4) ** 2 * (1, 1.5, 2.2)[n]   # la importancia de la competición (1 a 10) pesa más cuanto mayor es


def fin_del_dia(ahora):
    d = ahora.date() + dt.timedelta(days=ahora.hour >= 6)
    return dt.datetime.combine(d, dt.time(6), MADRID)   # lo de madrugada (América) cuenta como hoy


def dias_del_mes(ahora):
    """Peso de los días que quedan de mes después de hoy."""
    fin = (ahora.date().replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return sum(SEMANA[(ahora.date() + dt.timedelta(days=i)).weekday()] for i in range(1, (fin - ahora.date()).days))


def parte_de_hoy(quedan, ahora):
    w = SEMANA[ahora.weekday()]
    return max(0, quedan - RESERVA) * w / (w + dias_del_mes(ahora))


def presupuesto(quedan, partidos, ahora):
    """Lo que se puede gastar en releer durante el día: más cuando hay muchos partidos o son importantes."""
    hoy = sum(interes(p) for p in partidos if ahora < p["hora"] < fin_del_dia(ahora))
    peso = min(2.5, hoy / 25)   # 25: un día normal
    return int(max(0, quedan - RESERVA) * peso / (peso + dias_del_mes(ahora) + 0.01) / 2)


def planifica(partidos, coste, leido, ahora, cupo):
    """Horas de lectura para lo que queda de día. coste y leido van por grupo de ligas (gid)."""
    ps = [p for p in partidos if p.get("gid") and ahora < p["hora"] < fin_del_dia(ahora)]
    base = (fin_del_dia(ahora) - dt.timedelta(days=1)).date()
    pasadas = [dt.datetime.combine(base, h, MADRID) for h in PASADAS]
    noche = pasadas[-1]   # la última vale para todo lo que se juega después, también de madrugada
    leido = {g: [t] for g, t in leido.items()}
    out = []
    while True:
        mejor = None
        for g in {p["gid"] for p in ps}:
            suyos = [p for p in ps if p["gid"] == g]
            for ini in {p["hora"] for p in suyos}:
                t = max((x for x in pasadas if x <= ini - ANTES), default=None)
                if t is None or t < ahora + dt.timedelta(minutes=45) or coste[g] > cupo:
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
    tarde = pasadas[1]
    if ahora < tarde and ps and not any(abs(dt.datetime.fromisoformat(x["hora"]) - tarde) < dt.timedelta(hours=1, minutes=30) for x in out):
        out.append({"hora": tarde.isoformat(timespec="minutes"), "gid": None, "por": "", "n": 0})
    return sorted(out, key=lambda x: x["hora"])


def toca(estado, ahora):
    """Qué hay que hacer en esta pasada: "todo", una lista de lecturas pendientes o nada."""
    if estado.get("dia") != ahora.date().isoformat() and ahora.hour >= 8:
        return "todo"
    return [x for x in estado.get("plan", []) if not x.get("hecha") and dt.datetime.fromisoformat(x["hora"]) <= ahora]
