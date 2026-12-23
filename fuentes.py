"""Descarga de datos: football-data.co.uk (estadísticas y Bet365 básico) y OddsPapi (bet365.es, con Pinnacle de referencia)."""
import csv, gzip, io, json, os, time, difflib, unicodedata, urllib.request, urllib.parse, urllib.error
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo
import modelo as M, plan as A

AQUI = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(AQUI, "cache")
MADRID, LONDRES = ZoneInfo("Europe/Madrid"), ZoneInfo("Europe/London")
LIGAS = {"SP1": "LaLiga", "E0": "Premier League", "I1": "Serie A", "D1": "Bundesliga", "F1": "Ligue 1",
         "SP2": "LaLiga 2", "P1": "Liga Portugal", "N1": "Eredivisie", "B1": "Liga belga", "T1": "Süper Lig",
         "G1": "Superliga griega", "SC0": "Premiership escocesa", "E1": "Championship", "I2": "Serie B",
         "D2": "2. Bundesliga", "F2": "Ligue 2", "E2": "League One", "E3": "League Two",
         "SC1": "Championship escocesa", "SC2": "League One escocesa", "SC3": "League Two escocesa"}


def importancia(div):
    return next((x[2] for x in (*GRANDES.values(), *TORNEOS.values()) if x[0] == div), 3)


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
        p = {"div": r["Div"], "liga": LIGAS[r["Div"]], "hora": hora.astimezone(MADRID),
             "local": r["HomeTeam"], "visit": r["AwayTeam"], "imp": importancia(r["Div"]), "cuotas": {}, "ref": {}, "arbitro": (r.get("Referee") or "").strip()}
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
        return [{"div": r["div"], "liga": LIGAS[r["div"]],
                 "hora": dt.datetime.fromisoformat(r["hora_madrid"]).replace(tzinfo=MADRID),
                 "local": r["local"], "visit": r["visitante"], "imp": importancia(r["div"]), "cuotas": {}, "ref": {}} for r in csv.DictReader(f)]


# ---------- OddsPapi ----------
API = "https://api.oddspapi.io/v4/"
CASAS = {"bet365": "bet365.es"}
REFERENCIA = "pinnacle+30"
FUTBOL = 10   # en OddsPapi
# torneo de OddsPapi: (división de football-data o None, nombre, importancia). Las cinco grandes se leen aparte, con Pinnacle.
GRANDES = {8: ("SP1", "LaLiga", 9), 17: ("E0", "Premier League", 9), 23: ("I1", "Serie A", 8), 35: ("D1", "Bundesliga", 8),
           34: ("F1", "Ligue 1", 8)}
TORNEOS = {
    7: (None, "Champions League", 10), 679: (None, "Europa League", 8), 34480: (None, "Conference League", 7),
    23755: (None, "Nations League", 8), 329: (None, "Copa del Rey", 8), 1: (None, "Eurocopa", 10), 851: (None, "Amistosos de selecciones", 4),
    270: (None, "Copa África", 6), 213: (None, "Supercopa de España", 8), 19: (None, "FA Cup", 6), 21: (None, "Copa de la Liga inglesa", 6),
    328: (None, "Copa de Italia", 6), 217: (None, "Copa de Alemania", 6), 335: (None, "Copa de Francia", 5),
    54: ("SP2", "LaLiga 2", 6), 18: ("E1", "Championship", 5.5), 238: ("P1", "Liga Portugal", 5.5), 37: ("N1", "Eredivisie", 5.5),
    53: ("I2", "Serie B", 5), 44: ("D2", "2. Bundesliga", 5), 182: ("F2", "Ligue 2", 4.8), 38: ("B1", "Liga belga", 5), 52: ("T1", "Süper Lig", 5),
    185: ("G1", "Superliga griega", 4.5), 36: ("SC0", "Premiership escocesa", 4.5), 24: ("E2", "League One", 4.2), 25: ("E3", "League Two", 4),
    206: ("SC1", "Championship escocesa", 3.6), 207: ("SC2", "League One escocesa", 2.8), 209: ("SC3", "League Two escocesa", 2.6),
    2296: (None, "Supercopa de Arabia", 5), 370: (None, "Copa de Israel", 2), 971: (None, "Liga de Emiratos", 2.5), 937: (None, "Liga marroquí", 2.5),
    358: (None, "Liga sudafricana", 2.5), 196: (None, "J1 League", 3.5), 183: (None, "Ligue 3", 2.8), 491: (None, "3. Liga", 3.2), 173: (None, "National League", 2.8),
    98: (None, "1. Lig turca", 2.5), 170: (None, "Liga croata", 2.8), 172: (None, "Liga checa", 2.8), 152: (None, "Liga rumana", 2.8), 218: (None, "Liga ucraniana", 2.5),
    203: (None, "Liga rusa", 2.5), 210: (None, "Liga serbia", 2.5), 334: (None, "EFL Trophy", 3), 266: (None, "Liga israelí", 2.5), 186: (None, "Superliga griega 2", 2.2),
    96: (None, "Copa de Turquía", 3.2), 341: (None, "Supercopa de Italia", 7), 465: (None, "Supercopa de Europa", 9), 16: (None, "Mundial", 10),
    357: (None, "Mundial de Clubes", 9), 133: (None, "Copa América", 9), 11: (None, "Clasificación para el Mundial", 8), 295: (None, "Clasificación para el Mundial (Sudamérica)", 7),
    384: (None, "Copa Libertadores", 7), 480: (None, "Copa Sudamericana", 6), 27464: (None, "Liga MX", 4), 696: (None, "Champions femenina", 5), 1127: (None, "Liga F", 3.5),
    2110: (None, "Copa del Rey saudí", 3.5), 375: (None, "Copa de Grecia", 3.2), 336: (None, "Copa de Portugal", 3.5), 330: (None, "Copa de Países Bajos", 3.5),
    34834: (None, "Primera Federación", 3.5), 242: (None, "MLS", 4), 955: (None, "Liga saudí", 3), 239: (None, "Liga Portugal 2", 3),
    45: (None, "Bundesliga austriaca", 3), 215: (None, "Superliga suiza", 3), 39: (None, "Superliga danesa", 3), 202: (None, "Liga polaca", 3),
    136: (None, "A-League", 2.8), 808: (None, "Liga egipcia", 2.5),
}
# Las que no están en la tabla entran detrás. Fuera lo juvenil, los filiales y los partidos simulados.
VETO = ("u17", "u18", "u19", "u20", "u21", "u23", "simulated", "srl", "youth", "primavera", "reserve", "novelties", "juvenil")
PAIS = {"England": "Inglaterra", "Spain": "España", "Italy": "Italia", "Germany": "Alemania", "France": "Francia", "Turkiye": "Turquía", "Greece": "Grecia", "Netherlands": "Países Bajos",
        "Belgium": "Bélgica", "Scotland": "Escocia", "Brazil": "Brasil", "Mexico": "México", "Egypt": "Egipto", "Morocco": "Marruecos", "Algeria": "Argelia", "Tunisia": "Túnez",
        "Saudi Arabia": "Arabia Saudí", "United Arab Emirates": "Emiratos", "Israel": "Israel", "Iran": "Irán", "Iraq": "Irak", "Jordan": "Jordania", "Bahrain": "Baréin", "Kuwait": "Kuwait",
        "South Africa": "Sudáfrica", "Thailand": "Tailandia", "Japan": "Japón", "Cameroon": "Camerún", "Romania": "Rumanía", "Hungary": "Hungría", "Poland": "Polonia", "Czechia": "Chequia",
        "Croatia": "Croacia", "Switzerland": "Suiza", "Denmark": "Dinamarca", "Sweden": "Suecia", "Norway": "Noruega", "Wales": "Gales", "Northern Ireland": "Irlanda del Norte", "Ireland": "Irlanda",
        "Russia": "Rusia", "Ukraine": "Ucrania", "Cyprus": "Chipre", "Azerbaijan": "Azerbaiyán", "Kenya": "Kenia", "USA": "EE. UU.", "Lebanon": "Líbano", "Syria": "Siria", "Singapore": "Singapur",
        "Malaysia": "Malasia", "International": "internacional", "International Clubs": "internacional", "England Amateur": "Inglaterra", "Spain Amateur": "España", "Ivory Coast": "Costa de Marfil",
        "Hong Kong, China": "Hong Kong", "Slovakia": "Eslovaquia", "Slovenia": "Eslovenia", "Rwanda": "Ruanda", "Ethiopia": "Etiopía"}
POR_CONSULTA = 5   # torneos que caben en una petición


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
ALIAS |= {"sporting gijon": "sp gijon", "real sporting de gijon": "sp gijon", "real sporting": "sp gijon", "sporting braga": "sp braga", "sc braga": "sp braga",
          "sporting lisbon": "sp lisbon", "sporting cp": "sp lisbon", "sporting clube de portugal": "sp lisbon", "sint truidense": "st truiden",
          "sint truidense vv": "st truiden", "k sint truidense vv": "st truiden", "union saint gilloise": "st gilloise", "royale union saint gilloise": "st gilloise",
          "royale union st gilloise": "st gilloise", "istanbul basaksehir": "buyuksehyr", "istanbul basaksehir fk": "buyuksehyr", "basaksehir": "buyuksehyr",
          "queens park rangers": "qpr", "queens park": "queen s park", "queens park fc": "queen s park", "queen of the south": "queen of sth",
          "queen of the south fc": "queen of sth", "west bromwich albion": "west brom", "1 fc nurnberg": "nurnberg", "1 fc nuremberg": "nurnberg",
          "inverness caledonian thistle": "inverness c", "inverness caledonian thistle fc": "inverness c", "raith rovers": "raith rvs", "raith rovers fc": "raith rvs",
          "airdrieonians": "airdrie utd", "airdrieonians fc": "airdrie utd", "airdrie united": "airdrie utd", "rc celta de vigo b": "celta b", "celta vigo b": "celta b",
          "celta fortuna": "celta b", "real sociedad b": "sociedad b", "heart of midlothian": "hearts", "sheffield wednesday": "sheffield weds",
          "levadiakos": "levadeiakos", "apo levadiakos": "levadeiakos", "apo levadiakos fc": "levadeiakos", "panaitolikos agrinio": "panetolikos",
          "dundee fc": "dundee"}
SOBRA = {"fc", "cf", "afc", "ac", "as", "ssc", "us", "ud", "cd", "rcd", "sc", "sv", "vfl", "vfb", "tsg", "rc", "ca",
         "club", "calcio", "de", "city", "town", "united", "hotspur", "albion", "hove", "and", "nfc", "nps", "05", "04", "1909", "1"}


def empareja(nombre, equipos, estricto=False):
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
    if estricto:   # cuando no se sabe de qué liga es, no vale lo parecido
        return None
    r = sorted(((difflib.SequenceMatcher(None, c, corto(k)).ratio(), e) for k, e in tabla.items()), reverse=True)
    if r and r[0][0] >= 0.84 and (len(r) == 1 or r[0][0] - r[1][0] > 0.12):
        return r[0][1]
    # "Greenock Morton FC" es Morton: todas las palabras del nombre corto están en el largo, y solo le pasa a un equipo
    ws = [w for w in n.split() if len(w) > 2]
    igual = lambda a, b: a == b or len(a) > 3 and (b.startswith(a) or a.startswith(b) and len(b) > 3 or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85)
    r = [e for k, e in tabla.items() if (t := [w for w in corto(k).split() if len(w) > 2]) and all(any(igual(w, x) for x in ws) for w in t)
         and n.split()[-1] not in ("b", "ii") and k.split()[-1] != "b"]
    return r[0] if len(r) == 1 else None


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

    def elige(self, fix, ahora):
        """Las competiciones de hoy aparte de las cinco grandes ligas, por grupos de cinco: [(torneos, consultas que cuesta)].
        De las importantes se lee también Pinnacle, la referencia para saber si una cuota de Bet365 es buena; de las demás, solo Bet365. Entran tantas como dé el cupo de hoy."""
        fin = dt.datetime.combine((ahora - dt.timedelta(hours=6)).date() + dt.timedelta(days=1), dt.time(6), MADRID)
        ts, grandes = {}, False
        for f in fix:
            t = f["tournamentId"]
            if f["sportId"] != FUTBOL or t not in TORNEOS and any(v in llano(f"{f.get('tournamentName')} {f.get('categoryName')}").split() for v in VETO):
                continue
            if t in GRANDES:
                grandes = True; continue
            ini = dt.datetime.fromisoformat(f["startTime"].replace("Z", "+00:00"))
            if ini > ahora + dt.timedelta(minutes=30):
                nombre = f"{f['tournamentName'].strip()} ({PAIS.get(f['categoryName'], f['categoryName'])})"
                x = ts.setdefault(t, [*(TORNEOS.get(t) or (None, nombre, 1.0)), 0, 0])
                x[3 if ini < fin else 4] += 1
        nota = lambda x: (x[1][2], x[1][3] + x[1][4])
        orden = sorted(((t, x) for t, x in ts.items() if x[3]), key=nota, reverse=True)
        manana = sorted(((t, x) for t, x in ts.items() if not x[3] and x[2] >= 6), key=nota, reverse=True)
        # para la mañana se usan tres cuartas partes de lo que toca hoy; el resto es para releer antes de los mejores partidos
        cupo = 0.75 * A.parte_de_hoy(self.quedan, ahora) - 1 - 2 * grandes
        sale = []
        if any(x[2] >= 6 for _, x in orden):
            g = (orden + manana)[:POR_CONSULTA]
            sale.append((g, 2)); cupo -= 2
            orden = orden[POR_CONSULTA:]; manana = [x for x in manana if x not in g]
        while orden and (cupo >= 1 or not sale):
            sale.append((orden[:POR_CONSULTA], 1)); orden = orden[POR_CONSULTA:]; cupo -= 1
        if orden:
            self.avisos.append(f"Hoy se quedan fuera {len(orden)} competiciones menores para no pasar del cupo")
        return [([[t, FUTBOL, x[0], x[1]] for t, x in g], n) for g, n in sale]

    def partidos(self, equipos, leer=()):
        """equipos: {división: nombres}. leer: grupos de torneos que se piden ahora, o "todo" para elegirlos según los partidos de hoy.
        Lo demás sale de la última lectura guardada. Devuelve los partidos y las casas con cuotas."""
        out, casas_ok, ahora = {}, set(), dt.datetime.now(MADRID)
        utc = lambda t: t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        ruta = os.path.join(CACHE, "futbol.json.gz")
        self.fallos, self.todo = set(), leer == "todo"
        guarda = {"casas": {}, "grupos": {}, "nombres": {}, "grandes": ""}
        if os.path.exists(ruta):
            with gzip.open(ruta, "rt", encoding="utf-8") as h:
                guarda = json.load(h)
        else:
            self.todo = True
        gid_g = ",".join(map(str, GRANDES))
        if self.todo:
            fix = []
            try:
                fix = self.pide("fixtures", **{"from": utc(ahora), "to": utc(ahora + dt.timedelta(hours=47)), "hasOdds": "true",
                                               "bookmakers": CASAS["bet365"], "sportId": FUTBOL})
            except RuntimeError as e:
                self.avisos.append(f"Calendario de cuotas: {e}")
            for f in fix:
                if f["sportId"] == FUTBOL:
                    guarda["nombres"].update({str(f[f"participant{n}Id"]): f.get(f"participant{n}Name") for n in (1, 2)})
            menores = self.elige(fix, ahora) if fix else [([[t, FUTBOL, *TORNEOS[t][:2]] for t in (7, 679, 34480, 54, 18)], 1)]   # sin calendario, lo de siempre
            guarda["grupos"] = {gid_g: {"t": [[t, FUTBOL, *x[:2]] for t, x in GRANDES.items()], "n": 2}}
            guarda["grupos"] |= {",".join(str(t[0]) for t in g): {"t": g, "n": n} for g, n in menores}
            leer = set(guarda["grupos"])
            # las grandes, solo si juegan pronto o hace tres días que no se miran
            if fix and not any(f["tournamentId"] in GRANDES for f in fix) and guarda["grandes"] > (ahora - dt.timedelta(days=2, hours=20)).isoformat():
                leer.discard(gid_g)
        self.coste = {i: min(g["n"], 2) for i, g in guarda["grupos"].items()}
        for gid in [i for i in guarda["grupos"] if i in leer]:
            for casa, slug in (*CASAS.items(), ("pinnacle", REFERENCIA))[:self.coste[gid]]:
                if self.hechas >= self.quedan:
                    self.avisos.append("Cupo mensual de OddsPapi agotado: quedan las últimas cuotas leídas"); break
                time.sleep(1.1)
                try:
                    fs = self.pide("odds-by-tournaments", bookmaker=slug, oddsFormat="decimal", tournamentIds=gid)
                except RuntimeError as e:
                    self.avisos.append(f"{slug}: {e}"); self.fallos.add(gid); continue
                if gid == gid_g:
                    guarda["grandes"] = ahora.isoformat()
                guarda["casas"].setdefault(casa, {}).update({f["fixtureId"]: [ahora.isoformat(timespec="minutes"), f] for f in (fs if isinstance(fs, list) else [])})
        guarda["casas"] = {c: fs for c, fs in guarda["casas"].items() if c in (*CASAS, "pinnacle")}
        for casa, fs in guarda["casas"].items():   # fuera lo ya jugado y lo leído hace más de cuatro días
            guarda["casas"][casa] = {i: x for i, x in fs.items() if x[1].get("startTime", "") > utc(ahora) and x[0] > (ahora - dt.timedelta(days=4)).isoformat()}
        with gzip.open(ruta + ".tmp", "wt", encoding="utf-8", compresslevel=3) as h:
            json.dump(guarda, h, separators=(",", ":"))
        os.replace(ruta + ".tmp", ruta)
        info = {t: (t, FUTBOL, *x[:2]) for t, x in {**TORNEOS, **GRANDES}.items()} | {t[0]: t for g in guarda["grupos"].values() for t in g["t"]}
        grupo = {t[0]: i for i, g in guarda["grupos"].items() for t in g["t"]}
        self.leido = {}
        for casa, slug in (*CASAS.items(), ("pinnacle", REFERENCIA)):
            for t0, f in guarda["casas"].get(casa, {}).values():
                gid = grupo.get(f["tournamentId"])
                if gid:
                    self.leido[gid] = max(t0, self.leido.get(gid, t0))
                t = info.get(f.get("tournamentId"))
                bk = (f.get("bookmakerOdds") or {}).get(slug)
                if not t or not bk or bk.get("suspended") or bk.get("bookmakerIsActive") is False:
                    continue
                p = out.get(f["fixtureId"])
                if not p:
                    l, v = (f.get(f"participant{n}Name") or guarda["nombres"].get(str(f[f"participant{n}Id"])) for n in (1, 2))
                    if not l or not v:
                        eqs = self.catalogo(f"equipos-{t[1]}", 30, "participants", sportId=t[1])
                        l, v = (eqs.get(str(f[f"participant{n}Id"])) for n in (1, 2))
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
                        "div": div, "liga": t[3], "id": f["fixtureId"], "ids": {}, "gid": gid, "leido": t0, "menor": not div and {**TORNEOS, **GRANDES}.get(t[0], (0, 0, 1))[2] < 7, "imp": {**TORNEOS, **GRANDES}.get(t[0], (0, 0, 1))[2],
                       
                        "hora": dt.datetime.fromisoformat(f["startTime"].replace("Z", "+00:00")).astimezone(MADRID),
                        "local": l, "visit": v, "cuotas": {}, "ref": {}}
                self.lee_mercados(p, casa, bk.get("markets") or {}, t[1])
                casas_ok.add(casa)
        return list(out.values()), casas_ok

    def resultados(self, hist, maximo=2):
        """Resuelve lo que no está en football-data.co.uk (jugadores, copas y ligas sin estadísticas). Una petición por partido."""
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
                ks = {n: clave(c, n, quien) for n in d}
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


def clave(c, salida, quien):
    """Mercado del catálogo -> (mercado, equipo o jugador, selección, línea). None: no lo usamos.
    Si no es del partido entero, el periodo va detrás de una arroba: "corners@p1" son los córners del primer tiempo."""
    t, per, h = c["marketType"], c["period"], float(c.get("handicap") or 0)
    o = salida.strip().lower()
    media = h % 0.5 == 0   # fuera los cuartos (2,25), que se pagan a medias; en las líneas enteras la probabilidad es la de ganar si no devuelven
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
