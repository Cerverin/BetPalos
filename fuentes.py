"""Descarga de datos: football-data.co.uk (estadísticas y Bet365 básico) y OddsPapi (bet365.es y winamax.es)."""
import csv, io, json, os, time, difflib, unicodedata, urllib.request, urllib.parse, urllib.error
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo
import modelo as M

AQUI = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(AQUI, "cache")
MADRID, LONDRES = ZoneInfo("Europe/Madrid"), ZoneInfo("Europe/London")
LIGAS = {"SP1": "LaLiga", "E0": "Premier League", "I1": "Serie A", "D1": "Bundesliga", "F1": "Ligue 1",
         "SP2": "LaLiga 2", "P1": "Liga Portugal", "N1": "Eredivisie", "B1": "Liga belga", "T1": "Süper Lig",
         "G1": "Superliga griega", "SC0": "Premiership escocesa", "E1": "Championship", "I2": "Serie B",
         "D2": "2. Bundesliga", "F2": "Ligue 2", "E2": "League One", "E3": "League Two",
         "SC1": "Championship escocesa", "SC2": "League One escocesa", "SC3": "League Two escocesa"}


def baja(url, intentos=3):
    for i in range(intentos):
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            cuerpo = e.read().decode("utf-8", "replace")[:300]
            if e.code == 429 and "RATE" in cuerpo and i < intentos - 1:
                time.sleep(3); continue
            raise RuntimeError(f"HTTP {e.code}: {cuerpo}") from None   # nunca la URL: lleva la clave
        except urllib.error.URLError as e:
            if i == intentos - 1:
                raise RuntimeError(f"sin conexión: {e.reason}") from None
            time.sleep(2)


def sin_margen(cuotas, total=1):
    """Probabilidades sin el margen de la casa. Las casas cargan más margen en las cuotas altas, así que se reparte
    con una potencia; en 8.396 partidos acierta mejor que el reparto proporcional."""
    bajo, alto = 0.3, 4.0
    for _ in range(40):
        k = (bajo + alto) / 2
        if sum(c ** -k for c in cuotas) > total:
            bajo = k
        else:
            alto = k
    return [c ** -k for c in cuotas]


# ---------- football-data.co.uk ----------
def temporadas(hoy):
    a = hoy.year if hoy.month >= 7 else hoy.year - 1
    return [f"{x % 100:02d}{(x + 1) % 100:02d}" for x in (a - 1, a)]


def historico(hoy, avisos):
    os.makedirs(CACHE, exist_ok=True)
    vieja, actual = temporadas(hoy)

    def trae(l):
        ps = []
        for t in (vieja, actual):
            ruta = os.path.join(CACHE, f"{l}-{t}.csv")
            if t == actual or not os.path.exists(ruta):
                try:
                    datos = baja(f"https://www.football-data.co.uk/mmz4281/{t}/{l}.csv")
                    with open(ruta, "wb") as f:
                        f.write(datos)
                except RuntimeError as e:
                    avisos.append(f"{LIGAS[l]} {t}: {e}")
            if os.path.exists(ruta):
                ps += M.leer_csv(ruta)
        return ps

    with ThreadPoolExecutor(5) as ex:
        return dict(zip(LIGAS, ex.map(trae, LIGAS)))


def num(x):
    try:
        v = float(x)
        return v if v > 1 else None
    except (TypeError, ValueError):
        return None


def proximos():
    """Próximos partidos con la cuota de Bet365 (1X2 y goles 2,5) y la media del mercado."""
    txt = baja("https://www.football-data.co.uk/fixtures.csv").decode("utf-8-sig", "replace")
    out = []
    for r in csv.DictReader(io.StringIO(txt)):
        if r.get("Div") not in LIGAS:
            continue
        hora = dt.datetime.combine(M.fecha(r["Date"]), dt.time.fromisoformat(r["Time"] or "12:00"), LONDRES)
        p = {"div": r["Div"], "liga": LIGAS[r["Div"]], "deporte": "futbol", "hora": hora.astimezone(MADRID),
             "local": r["HomeTeam"], "visit": r["AwayTeam"], "cuotas": {}, "ref": {}, "arbitro": (r.get("Referee") or "").strip()}
        for mercado, cols in (("1x2", (("H", "1"), ("D", "X"), ("A", "2"))),
                              ("goles", ((">2.5", "mas"), ("<2.5", "menos")))):
            linea = 2.5 if mercado == "goles" else None
            for casa, destino in (("B365", "bet365"), ("Avg", "media")):
                vals = [num(r.get(casa + c)) for c, _ in cols]
                if all(vals):
                    for v, q, (_, sel) in zip(vals, sin_margen(vals), cols):
                        k = (mercado, "", sel, linea)
                        p["ref"].setdefault(k, {})[destino] = q
                        if casa == "B365":
                            p["cuotas"].setdefault(k, {})["bet365"] = v
        out.append(p)
    return out


def calendario():
    """Partidos apuntados a mano en calendario.csv, para tener pronóstico antes de que haya cuotas."""
    ruta = os.path.join(AQUI, "calendario.csv")
    if not os.path.exists(ruta):
        return []
    with open(ruta, encoding="utf-8", newline="") as f:
        return [{"div": r["div"], "liga": LIGAS[r["div"]], "deporte": "futbol",
                 "hora": dt.datetime.fromisoformat(r["hora_madrid"]).replace(tzinfo=MADRID),
                 "local": r["local"], "visit": r["visitante"], "cuotas": {}, "ref": {}} for r in csv.DictReader(f)]


# ---------- OddsPapi ----------
API = "https://api.oddspapi.io/v4/"
CASAS = {"bet365": "bet365.es", "winamax": "winamax.es"}
REFERENCIA = "pinnacle+30"
# (deporte, división de football-data o None, categoría, nombres posibles). El orden es la prioridad.
TORNEOS = [
    [("Soccer", "SP1", "Spain", ["laliga"]), ("Soccer", "E0", "England", ["premier league"]),
     ("Soccer", "I1", "Italy", ["serie a"]), ("Soccer", "D1", "Germany", ["bundesliga"]),
     ("Soccer", "F1", "France", ["ligue 1"])],
    [("Soccer", None, "", ["uefa champions league"]), ("Soccer", None, "", ["uefa europa league"]),
     ("Soccer", None, "", ["uefa conference league", "uefa europa conference league"]),
     ("Soccer", None, "", ["uefa nations league"]), ("Soccer", None, "Spain", ["copa del rey"])],
    [("Basketball", None, "USA", ["nba"]), ("Basketball", None, "", ["euroleague"]),
     ("Basketball", None, "Spain", ["liga acb", "acb", "liga endesa"]), ("American Football", None, "USA", ["nfl"])],
]


NOMBRE = {"nba": "NBA", "euroleague": "Euroliga", "liga acb": "Liga ACB", "nfl": "NFL", "uefa champions league": "Champions League",
          "uefa europa league": "Europa League", "uefa conference league": "Conference League",
          "uefa nations league": "Nations League", "copa del rey": "Copa del Rey"}


def llano(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join("".join(c if c.isalnum() else " " for c in s).split())


ALIAS = {"genoa cfc": "genoa", "lazio rome": "lazio", "como 1907": "como", "acf fiorentina": "fiorentina",
         "juventus turin": "juventus", "deportivo alaves": "alaves", "rc deportivo de a coruna": "la coruna",
         "espanyol barcelona": "espanol", "real betis seville": "betis", "real sociedad san sebastian": "sociedad",
         "strasbourg alsace": "strasbourg", "aj auxerre": "auxerre", "estac troyes": "troyes", "stade brest 29": "brest",
         "ogc nice": "nice", "stade rennais fc": "rennes", "racing club de lens": "lens", "angers sco": "angers",
         "lille osc": "lille", "olympique lyon": "lyon", "fsv mainz": "mainz",
         "spurs": "tottenham", "man utd": "man united", "manchester united": "man united", "manchester city": "man city", "nottingham forest": "nott m forest",
         "atletico madrid": "ath madrid", "atletico de madrid": "ath madrid", "athletic bilbao": "ath bilbao",
         "athletic club": "ath bilbao", "real sociedad": "sociedad", "real betis": "betis", "rayo vallecano": "vallecano",
         "celta vigo": "celta", "celta de vigo": "celta", "espanyol": "espanol", "rcd espanyol": "espanol",
         "deportivo la coruna": "la coruna", "racing santander": "santander",
         "wolverhampton wanderers": "wolves", "paris saint germain": "paris sg", "inter milano": "inter",
         "inter milan": "inter", "borussia monchengladbach": "m gladbach", "bayer leverkusen": "leverkusen",
         "borussia dortmund": "dortmund", "eintracht frankfurt": "ein frankfurt", "1 fc koln": "fc koln",
         "1 fc cologne": "fc koln", "hamburger sv": "hamburg", "bayern munchen": "bayern munich",
         "olympique lyonnais": "lyon", "olympique marseille": "marseille", "hellas verona": "verona"}
SOBRA = {"fc", "cf", "afc", "ac", "as", "ssc", "us", "ud", "cd", "rcd", "sc", "sv", "vfl", "vfb", "tsg", "rc", "ca",
         "club", "calcio", "de", "city", "town", "united", "hotspur", "albion", "hove", "and", "05", "04", "1909", "1"}


def empareja(nombre, equipos):
    """Nombre de OddsPapi -> nombre de football-data; None si no está claro (mejor sin modelo que con otro equipo)."""
    n = llano(nombre)
    tabla = {llano(e): e for e in equipos}
    n = ALIAS.get(n, n)
    if n in tabla:
        return tabla[n]
    corto = lambda s: " ".join(w for w in s.split() if w not in SOBRA) or s
    c = ALIAS.get(corto(n), corto(n))
    iguales = [e for k, e in tabla.items() if c in (k, corto(k))]
    if iguales:
        return iguales[0] if len(iguales) == 1 else None
    r = sorted(((difflib.SequenceMatcher(None, c, corto(k)).ratio(), e) for k, e in tabla.items()), reverse=True)
    return r[0][1] if r and r[0][0] >= 0.84 and (len(r) == 1 or r[0][0] - r[1][0] > 0.12) else None


class OddsPapi:
    def __init__(self, clave, hoy, avisos):
        self.clave, self.hoy, self.avisos = clave, hoy, avisos
        self.hechas = 0
        c = self.pide("account")
        c = next((x for x in c.get("subscriptions", []) if x.get("is_active")), c)
        lim, usadas = c.get("request_limit"), c.get("request_count")
        self.quedan = lim - usadas if isinstance(lim, (int, float)) and isinstance(usadas, (int, float)) else 8

    def pide(self, ruta, **q):
        q["apiKey"] = self.clave
        r = json.loads(baja(API + ruta + "?" + urllib.parse.urlencode(q)))
        self.hechas += ruta != "account"
        return r

    def catalogo(self, nombre, dias, ruta, **q):
        f = os.path.join(CACHE, nombre + ".json")
        if os.path.exists(f) and time.time() - os.path.getmtime(f) < dias * 86400:
            with open(f) as h:
                return json.load(h)
        if self.quedan <= self.hechas:
            raise RuntimeError("cupo mensual agotado")
        d = self.pide(ruta, **q)
        os.makedirs(CACHE, exist_ok=True)
        with open(f, "w") as h:
            json.dump(d, h)
        return d

    def torneos(self):
        ids = {llano(s["sportName"]): s["sportId"] for s in self.catalogo("deportes", 90, "sports")}
        grupos = []
        for g in TORNEOS:
            sale = []
            for dep, div, cat, nombres in g:
                sid = ids.get(llano(dep), {"Soccer": 10}.get(dep))
                if sid is None:
                    self.avisos.append(f"OddsPapi no tiene {dep}"); continue
                ts = self.catalogo(f"torneos-{sid}", 30, "tournaments", sportId=sid)
                t = [t for t in ts if llano(t["tournamentName"]) in nombres
                     and (not cat or llano(t.get("categoryName")) == llano(cat))]
                if not t:
                    self.avisos.append(f"OddsPapi: no encuentro {nombres[0]}"); continue
                sale.append((t[0]["tournamentId"], sid, div, dep, NOMBRE.get(nombres[0], nombres[0])))
            grupos.append(sale)
        return grupos

    def partidos(self, equipos, leer=()):
        """equipos: {división: nombres}. leer: grupos de ligas que se piden ahora, o "todo" (los que tienen partidos cerca).
        Lo demás sale de la última lectura guardada. Devuelve los partidos y las casas con cuotas."""
        out, casas_ok, ahora = {}, set(), dt.datetime.now(MADRID)
        grupos = self.torneos()
        plan = [(g, c) for g in grupos[:1] for c in (*CASAS.items(), ("pinnacle", REFERENCIA))]
        plan += [(g, c) for g in grupos[1:] for c in CASAS.items()]
        plan = [(g, ",".join(str(t[0]) for t in g), casa, slug) for g, (casa, slug) in plan if g]
        self.coste, self.leido, self.fallos = {}, {}, set()
        fichero = lambda gid, casa: os.path.join(CACHE, f"cuotas-{gid.replace(',', '-')}-{casa}.json")
        guardado = {}
        for g, gid, casa, slug in plan:
            self.coste[gid] = self.coste.get(gid, 0) + 1
            if os.path.exists(fichero(gid, casa)):
                with open(fichero(gid, casa), encoding="utf-8") as h:
                    guardado[gid, casa] = json.load(h)

        def cerca(gid):
            """¿Hay que leerlo esta mañana? Si su próximo partido está lejos se mira solo cada 3 días."""
            xs = [v for (i, _), v in guardado.items() if i == gid]
            if not xs or min(v["t"] for v in xs) < (ahora - dt.timedelta(days=2, hours=20)).isoformat():
                return True
            ya, lim = ahora.astimezone(dt.timezone.utc).isoformat()[:16], (ahora + dt.timedelta(hours=40)).astimezone(dt.timezone.utc).isoformat()[:16]
            return any(ya < f.get("startTime", "")[:16] < lim for v in xs for f in v["d"])
        pedir = {gid for _, gid, _, _ in plan if (cerca(gid) if leer == "todo" else gid in leer)}
        for g, gid, casa, slug in plan:
            # un grupo que no se ha leído nunca se pide siempre
            if gid in pedir or (gid, casa) not in guardado:
                if self.hechas >= self.quedan:
                    self.avisos.append("Cupo mensual de OddsPapi agotado: quedan las últimas cuotas leídas")
                    self.fallos.add(gid)
                else:
                    time.sleep(1.1)
                    try:
                        fs = self.pide("odds-by-tournaments", bookmaker=slug, oddsFormat="decimal", tournamentIds=gid)
                        guardado[gid, casa] = {"t": ahora.isoformat(timespec="minutes"), "d": fs if isinstance(fs, list) else []}
                        with open(fichero(gid, casa), "w", encoding="utf-8") as h:
                            json.dump(guardado[gid, casa], h, separators=(",", ":"))
                    except RuntimeError as e:
                        self.avisos.append(f"{slug}: {e}"); self.fallos.add(gid)
            if (gid, casa) not in guardado:
                continue
            fs, t = guardado[gid, casa]["d"], guardado[gid, casa]["t"]
            self.leido[gid] = min(t, self.leido.get(gid, t))
            info = {t[0]: t for t in g}
            for f in fs:
                t0, t = guardado[gid, casa]["t"], info.get(f.get("tournamentId"))
                bk = (f.get("bookmakerOdds") or {}).get(slug)
                if not t or not bk or bk.get("suspended") or bk.get("bookmakerIsActive") is False:
                    continue
                p = out.get(f["fixtureId"])
                if not p:
                    eqs = self.catalogo(f"equipos-{t[1]}", 30, "participants", sportId=t[1])
                    l, v = (f.get(f"participant{n}Name") or eqs.get(str(f[f"participant{n}Id"])) for n in (1, 2))
                    if not l or not v:
                        self.avisos.append("Un partido se queda fuera: OddsPapi no da el nombre de los equipos"); continue
                    div = t[2]
                    if div:
                        a, b = empareja(l, equipos[div]), empareja(v, equipos[div])
                        if a and b and a != b:
                            l, v = a, b
                        else:
                            self.avisos.append(f"Sin estadísticas para {l} - {v}"); div = None
                    p = out[f["fixtureId"]] = {
                        "div": div, "liga": LIGAS.get(t[2]) or t[4], "id": f["fixtureId"], "ids": {}, "gid": gid, "leido": t0,
                        "deporte": {"Soccer": "futbol", "Basketball": "baloncesto"}.get(t[3], "nfl"),
                        "hora": dt.datetime.fromisoformat(f["startTime"].replace("Z", "+00:00")).astimezone(MADRID),
                        "local": l, "visit": v, "cuotas": {}, "ref": {}}
                self.lee_mercados(p, casa, bk.get("markets") or {}, t[1])
                casas_ok.add(casa)
        return list(out.values()), casas_ok

    def resultados(self, hist, maximo=3):
        """Resuelve lo que no está en football-data.co.uk (baloncesto, NFL, jugadores). Una petición por partido."""
        limite = (dt.datetime.now(MADRID) - dt.timedelta(hours=5)).isoformat()
        pend = {}
        for b in hist:
            if b["estado"] == "pendiente":
                for x in b["patas"]:
                    if "ok" not in x and x.get("ids") and x["hora"] < limite and not (x["div"] and M.sabe(x["k"])):
                        pend.setdefault(x["id"], []).append(x)
        for fid, xs in list(pend.items())[:maximo]:
            if self.hechas >= self.quedan:
                break
            time.sleep(2.1)
            try:
                r = self.pide("settlements", fixtureId=fid).get("markets", {})
            except RuntimeError as e:
                self.avisos.append(f"Resultados: {e}"); continue
            for x in xs:
                m, o, j = x["ids"]
                v = r.get(m, {}).get("outcomes", {}).get(o, {}).get("players", {}).get(j, {}).get("result")
                if v in ("WIN", "LOSE"):
                    x["ok"] = v == "WIN"
                elif v in ("PUSH", "CANCELLED"):
                    x["ok"], x["nula"] = True, True

    def lee_mercados(self, p, casa, mk, sid):
        cat = {str(m["marketId"]): m for m in self.catalogo(f"mercados-{sid}", 30, "markets", sportId=sid)}
        for mid, m in mk.items():
            c = cat.get(str(mid))
            if not c or m.get("marketActive") is False:
                continue
            nombres = {str(o["outcomeId"]): o["outcomeName"] for o in c["outcomes"]}
            jug = {}
            for oid, o in (m.get("outcomes") or {}).items():
                for pid, x in (o.get("players") or {}).items():
                    if x.get("active") is not False and num(x.get("price")) and str(oid) in nombres:
                        jug.setdefault(pid, {})[nombres[str(oid)]] = (float(x["price"]), x.get("playerName"))
            for pid, d in jug.items():
                quien = next(iter(d.values()))[1] or ""
                ks = {n: clave(c, n, quien, p["deporte"]) for n in d}
                if not all(ks.values()):
                    ks = {n: k for n, k in ks.items() if k and "+" in n}
                if not ks:
                    continue
                for n, k in ks.items():
                    oid = next(o for o, x in nombres.items() if x == n)
                    p["ids"][k] = (str(mid), oid, pid)
                    if casa != "pinnacle":
                        p["cuotas"].setdefault(k, {})[casa] = d[n][0]
                # quitar el margen solo tiene sentido si las opciones se excluyen entre sí ("1+", "2+" no)
                casi = c["marketType"].split("-team")[0] in CASI_COMPLETOS
                if len(ks) == len(d) > 1 and (casi or len(d) == len(nombres) and not any("+" in n for n in d)):
                    s = sum(1 / v[0] for v in d.values())
                    obj = 2 if ks[n][0].startswith("doble") else 1
                    if obj * (1.0 if casi else 0.98) <= s < obj * 1.6:
                        for k, q in zip(ks.values(), sin_margen([d[n][0] for n in ks], obj)):
                            p["ref"].setdefault(k, {})[casa] = q


# Nombre propio de los mercados que ya tienen modelo o etiqueta corta; el resto conserva el tipo del catálogo
PREFIJOS = {"totals": "goles", "totals-corners": "corners", "totals-bookings": "tarjetas", "totals-shots": "tiros",
            "totals-shotsongoal": "puerta", "totals-saves": "paradas", "totals-fouls": "faltas",
            "spreads": "handicap", "doublechance": "doble", "bothteamsscore": "ambos", "moneyline": "ganador"}
SELES = {"over": "mas", "under": "menos", "yes": "si", "no": "no"}
# Mercados cuyas opciones se excluyen entre sí aunque la casa no las liste todas (faltan solo las rarísimas)
CASI_COMPLETOS = {"correctscore", "exactscore", "winningmargin"}
DIRECTO = {"fulltime", "result"}


def clave(c, salida, quien, deporte):
    """Mercado del catálogo -> (mercado, equipo o jugador, selección, línea). None: no lo usamos.
    Si no es del partido entero, el periodo va detrás de una arroba: "corners@p1" son los córners del primer tiempo."""
    t, per, h = c["marketType"], c["period"], float(c.get("handicap") or 0)
    o = salida.strip().lower()
    media = abs(h) % 1 == 0.5   # solo líneas ,5: sin devoluciones
    futbol = deporte == "futbol"
    # en baloncesto y NFL "fulltime" es sin prórroga y "result" con ella: solo se distinguen donde importa
    sufijo = "" if per in DIRECTO else "@" + per
    if quien:
        tipo = "j:" + t.removeprefix("playertotals-").removeprefix("players-")
        if o.endswith("+") and o[:-1].isdigit() and int(o[:-1]) > 0:   # "2+" es más de 1,5
            return (tipo + sufijo, quien, "mas", int(o[:-1]) - 0.5)
        if o in ("over", "under"):
            return (tipo + sufijo, quien, SELES[o], h) if media else None
        return (tipo + sufijo, quien, SELES[o], None) if o in ("yes", "no") else None
    if c.get("playerProp"):
        return None
    eq = ""
    if t[-6:] in ("-team1", "-team2"):
        eq, t = "LV"[int(t[-1]) - 1], t[:-6].replace("teamtotals", "totals")
    m = PREFIJOS.get(t, t)
    if m == "goles" and not futbol:
        m = "puntos"
    if o in ("over", "under"):
        return (m + sufijo, eq, SELES[o], h) if media else None
    if t.startswith("spreads"):
        if t == "spreads-european":   # con empate: la línea es siempre la del local
            return ("handicap3" + sufijo, "", o.upper(), h) if o in ("1", "x", "2") and h else None
        return (m + sufijo, "", o, h if o == "1" else -h) if media and o in ("1", "2") else None
    if m == "doble":
        o = {"2x": "x2"}.get(o, o)
    if t.startswith("race"):
        return (m + sufijo, eq, o, h)
    return (m + sufijo, eq, SELES.get(o, o.upper()), None)
