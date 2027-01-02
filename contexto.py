"""Lo que rodea a cada partido: onces probables, bajas, árbitro, racha, descanso y titulares  ->  web/contexto.json
Uso suelto: python3 -I contexto.py (lo actualiza sin gastar cupo de OddsPapi). Si una fuente falla, el partido sale sin ese dato."""
import sys, os, re, html, json, gzip, difflib, urllib.parse, urllib.request, datetime as dt, xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modelo as M, fuentes as F

ESPN = "https://site.api.espn.com/apis/site/v2/sports/"
LIGA = {"SP1": "esp.1", "E0": "eng.1", "I1": "ita.1", "D1": "ger.1", "F1": "fra.1", "SP2": "esp.2", "E1": "eng.2", "E2": "eng.3", "E3": "eng.4", "P1": "por.1",
        "N1": "ned.1", "B1": "bel.1", "T1": "tur.1", "G1": "gre.1", "SC0": "sco.1", "SC1": "sco.2", "I2": "ita.2", "D2": "ger.2", "F2": "fra.2",
        "Champions League": "uefa.champions", "Europa League": "uefa.europa", "Conference League": "uefa.europa.conf", "Champions femenina": "uefa.wchampions",
        "Copa del Rey": "esp.copa_del_rey", "Supercopa de España": "esp.super_cup", "Nations League": "uefa.nations", "Eurocopa": "uefa.euro", "Mundial": "fifa.world",
        "Amistosos de selecciones": "fifa.friendly", "Copa África": "caf.nations", "FA Cup": "eng.fa", "Copa de la Liga inglesa": "eng.league_cup", "EFL Trophy": "eng.trophy",
        "National League": "eng.5", "Copa de Italia": "ita.coppa_italia", "Copa de Alemania": "ger.dfb_pokal", "Copa de Francia": "fra.coupe_de_france",
        "Copa de Portugal": "por.taca.portugal", "Copa de Países Bajos": "ned.cup", "MLS": "usa.1", "Liga MX": "mex.1", "Liga saudí": "ksa.1", "Copa del Rey saudí": "ksa.kings.cup",
        "Copa Libertadores": "conmebol.libertadores", "Copa Sudamericana": "conmebol.sudamericana", "A-League": "aus.1", "J1 League": "jpn.1", "Liga sudafricana": "rsa.1",
        "Liga rusa": "rus.1", "Bundesliga austriaca": "aut.1", "Superliga danesa": "den.1", "Superliga suiza": "sui.1", "Liga checa": "cze.1", "Liga rumana": "rou.1",
        "Liga israelí": "isr.1", "Liga F": "esp.w.1"}
GRANDES = {"SP1", "E0", "I1", "D1", "F1"}
DIAS, ULTIMOS, MAX_FICHAS, MAX_NOTICIAS = 5, 5, 320, 60


def trae(url):
    q = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible)"})
    with urllib.request.urlopen(q, timeout=30) as r:
        b = r.read()
    return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b


def espn(ruta):
    return json.loads(trae(ESPN + ruta))


def en_paralelo(f, xs, avisos, que, hilos=8):
    """{x: f(x)} sin los que fallan; un solo aviso por fuente."""
    fallos = []

    def g(x):
        try:
            return x, f(x)
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, ET.ParseError) as e:
            fallos.append(type(e).__name__)
            return x, None
    with ThreadPoolExecutor(hilos) as ex:
        out = {x: v for x, v in ex.map(g, xs) if v is not None}
    if fallos:
        avisos.append(f"{que}: {len(fallos)} sin leer ({fallos[0]})")
    return out


def corto(n):
    n = F.ALIAS.get(F.llano(n), F.llano(n))
    c = " ".join(w for w in n.split() if w not in F.SOBRA) or n
    return n if c in ("man", "sheffield", "real", "bristol", "dundee") else c   # "Man City" y "Man United" no son "man"


def parecido(a, b):
    a, b = corto(a), corto(b)
    r = difflib.SequenceMatcher(None, a, b).ratio()
    x, y = set(a.split()), set(b.split())
    return 1.0 if a == b else max(r, 0.9) if x <= y or y <= x else r


# ---------- ESPN ----------
def eventos(partidos, avisos):
    """Une cada partido con el de ESPN: misma hora y nombres parecidos."""
    def ruta(p):
        s = LIGA.get(p["div"]) or LIGA.get(p["liga"])
        return s and "soccer/" + s
    # el día de ESPN es el de Nueva York
    dia = lambda p: (p["hora"].astimezone(dt.timezone.utc) - dt.timedelta(hours=5)).strftime("%Y%m%d")
    dias = {(ruta(p), dia(p)) for p in partidos if ruta(p)}
    tab = en_paralelo(lambda x: espn(f"{x[0]}/scoreboard?dates={x[1]}")["events"], dias, avisos, "Calendario de ESPN")
    for p in partidos:
        mejor = (0.6, None)
        for e in tab.get((ruta(p), dia(p)), []):
            h = dt.datetime.fromisoformat(e["date"].replace("Z", "+00:00"))
            if abs((h - p["hora"]).total_seconds()) > 5400:
                continue
            c = {x["homeAway"]: x["team"] for x in e["competitions"][0]["competitors"]}
            s = (parecido(p["local"], c["home"]["displayName"]) + parecido(p["visit"], c["away"]["displayName"])) / 2
            if s > mejor[0]:
                mejor = (s, (ruta(p), e["id"], c["home"], c["away"], (e["competitions"][0].get("venue") or {}).get("fullName")))
        p["espn"] = mejor[1]


def ultimos(eq, hoy):
    """Últimos partidos oficiales de un equipo, el más reciente primero."""
    out = []
    for e in espn(f"soccer/all/teams/{eq}/schedule").get("events", []):
        c = e["competitions"][0]
        if not c["status"]["type"].get("completed") or "friendly" in (e.get("league") or {}).get("slug", ""):
            continue
        yo = next(x for x in c["competitors"] if x["team"]["id"] == eq)
        riv = next(x for x in c["competitors"] if x["team"]["id"] != eq)
        a, b = (float(x["score"]["value"]) for x in (yo, riv))
        out.append({"id": e["id"], "fecha": e["date"][:10], "rival": riv["team"].get("shortDisplayName") or riv["team"]["displayName"],
                    "casa": yo["homeAway"] == "home", "a": a, "b": b, "liga": (e.get("league") or {}).get("slug")})
    return sorted((x for x in out if x["fecha"] < hoy.isoformat()), key=lambda x: x["fecha"], reverse=True)[:ULTIMOS]


def linea(pos):
    if pos.startswith("G"):
        return 0
    if pos.startswith("CD") or pos in ("LB", "RB", "D", "SW", "LWB", "RWB"):
        return 1
    return 3 if pos.startswith(("F", "CF", "LF", "RF", "S")) else 2


def ficha(ev):
    """Resumen de un partido jugado: alineación y números de cada jugador. Se guarda, porque ya no cambia."""
    s, out = espn(f"soccer/all/summary?event={ev}"), {}
    for r in s.get("rosters", []):
        js = []
        for j in r.get("roster", []):
            v = {x["name"]: x.get("value") or 0 for x in j.get("stats", [])}
            js.append([j["athlete"]["displayName"], linea((j.get("position") or {}).get("abbreviation", "")), int(j["starter"]),
                       *(int(v.get(k, 0)) for k in ("totalGoals", "totalShots", "shotsOnTarget", "foulsCommitted", "yellowCards", "redCards"))])
        if js:
            out[r["team"]["id"]] = [r.get("formation"), js]
    return out


def fichas(pedidas, avisos):
    f = os.path.join(F.CACHE, "fichas.json")
    guarda = {}
    if os.path.exists(f):
        with open(f, encoding="utf-8") as h:
            guarda = json.load(h)
    faltan = [x for x in dict.fromkeys(pedidas) if x not in guarda]
    if len(faltan) > MAX_FICHAS:
        avisos.append(f"Alineaciones: {len(faltan) - MAX_FICHAS} partidos quedan para la próxima actualización")
    nuevas = en_paralelo(ficha, faltan[:MAX_FICHAS], avisos, "Alineaciones de ESPN", 10)
    usadas = set(pedidas)
    guarda = {k: v for k, v in guarda.items() if k in usadas} | nuevas
    os.makedirs(F.CACHE, exist_ok=True)
    with open(f, "w", encoding="utf-8") as h:
        json.dump(guarda, h, ensure_ascii=False, separators=(",", ":"))
    return guarda


def once(eq, ult, fich, fuera):
    """Los once que más han sido titulares últimamente, sin los que no pueden jugar. Es una estimación, no una filtración."""
    js, formas, ausentes, n = {}, Counter(), [], 0
    for i, u in enumerate(ult):
        f = fich.get(u["id"], {}).get(eq)
        if not f or sum(j[2] for j in f[1]) != 11:
            continue
        n += 1
        w = 0.85 ** i
        if f[0]:
            formas[f[0]] += w
        for nom, li, tit, *v in f[1]:
            x = js.setdefault(nom, {"w": 0, "tit": 0, "pos": Counter(), "v": [0] * 6, "ult": None})
            x["w"] += w * tit; x["tit"] += tit
            if tit:
                x["pos"][li] += 1
            x["v"] = [a + b for a, b in zip(x["v"], v)]
            if x["ult"] is None:
                x["ult"] = i
            if i == 0 and v[5]:
                ausentes.append([nom, "Sanción posible", "vio la roja en el último partido"])
    if n < 2:
        return None, []
    primero = next(i for i, u in enumerate(ult) if fich.get(u["id"], {}).get(eq))
    for nom, x in js.items():
        if x["ult"] > primero and x["tit"] >= 3:
            ausentes.append([nom, "En duda", "titular habitual que no entró en la última convocatoria"])
    no = {F.llano(a[0]) for a in ausentes} | {F.llano(a) for a in fuera}
    falta = lambda nom: F.llano(nom) in no or any(set(q.split()) <= set(F.llano(nom).split()) for q in no)
    ok = sorted((nom for nom in js if js[nom]["tit"] and not falta(nom)), key=lambda k: -js[k]["w"])
    por = [k for k in ok if js[k]["pos"].most_common(1)[0][0] == 0][:1]
    resto = [k for k in ok if js[k]["pos"].most_common(1)[0][0] != 0][:10]
    xi = sorted(por + resto, key=lambda k: js[k]["pos"].most_common(1)[0][0])
    return {"forma": formas.most_common(1)[0][0] if formas else None, "de": n,
            "once": [[k, js[k]["pos"].most_common(1)[0][0], js[k]["tit"], *js[k]["v"][:5]] for k in xi]}, ausentes


# ---------- bajas ----------
PARTES = {"thigh": "muslo", "knee": "rodilla", "hamstring": "isquiotibiales", "ankle": "tobillo", "calf": "gemelo", "groin": "aductor", "foot": "pie",
          "back": "espalda", "shoulder": "hombro", "hip": "cadera", "muscle": "músculo", "muscular": "músculo", "achilles": "tendón de Aquiles",
          "head": "cabeza", "concussion": "conmoción", "wrist": "muñeca", "hand": "mano", "finger": "dedo", "thumb": "pulgar", "toe": "dedo del pie",
          "elbow": "codo", "neck": "cuello", "illness": "enfermedad", "rib": "costillas", "ribs": "costillas", "quadriceps": "cuádriceps", "quad": "cuádriceps",
          "leg": "pierna", "arm": "brazo", "chest": "pecho", "knock": "golpe", "personal": "motivos personales", "suspension": "sanción", "rest": "descanso",
          "suspended": "sanción", "heel": "talón", "shin": "espinilla", "abdomen": "abdomen", "oblique": "oblicuo", "biceps": "bíceps", "pectoral": "pectoral",
          "forearm": "antebrazo", "eye": "ojo", "adductor": "aductor", "glute": "glúteo", "coach's decision": "decisión técnica"}
MESES = dict(zip("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), "ene feb mar abr may jun jul ago sep oct nov dic".split()))


def parte(s):
    s = (s or "").lower()
    return PARTES.get(s) or next((v for k, v in PARTES.items() if re.search(rf"\b{re.escape(k)}\b", s)), "")


def bajas_premier():
    d = json.loads(trae("https://fantasy.premierleague.com/api/bootstrap-static/"))
    eq = {t["id"]: t["name"] for t in d["teams"]}
    out = defaultdict(list)
    for j in sorted(d["elements"], key=lambda j: -j["minutes"]):
        if j["status"] not in "ids" or not j["minutes"]:
            continue
        txt = [parte(j["news"].split(" - ")[0])]
        m = re.search(r"back (\d+) (\w{3})", j["news"])
        if m:
            txt.append(f"vuelve hacia el {m[1]} {MESES.get(m[2], m[2])}")
        if j["status"] == "d" and j["chance_of_playing_next_round"]:
            txt.append(f"{j['chance_of_playing_next_round']} % de opciones de jugar")
        out[eq[j["team"]]].append([f"{j['first_name'].split()[0]} {j['web_name']}" if " " not in j["web_name"] and "." not in j["web_name"]
                                   and j["first_name"].split()[0] != j["web_name"] else j["web_name"],
                                   {"i": "Lesión", "d": "En duda", "s": "Sanción"}[j["status"]], ", ".join(filter(None, txt))])
    return out


# ---------- Google News ----------
PALABRAS = "lesión OR baja OR duda OR convocatoria OR sancionado OR alineación OR rotaciones"
INTERES = re.compile(r"lesi|\bbajas?\b|\bdudas?\b|sanci|convoca|alineaci|\bonces?\b|rotaci|descans|regres|vuelve|recupera|expuls|dimi|destitu|cesad|entrenador|ausen|parte médico|se pierde|operad|roja|injur|doubt|suspend|lineup|return", re.I)
RUIDO = re.compile(r"en vivo|en directo|dónde ver|donde ver|online|horario|cuotas|apuesta|apostar|pron[oó]stico|gratis|stream|entradas|resultados|\btv\b|fantasy|biwenger|comunio|\bfemenin|\bsub-?\d\d|juvenil|temporada baja|baja el valor|\bcantera", re.I)


def titulares(q, dias, hl="es"):
    gl = hl[-2:].upper()
    u = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": f"{q} when:{dias}d", "hl": hl, "gl": gl, "ceid": f"{gl}:{hl[:2]}"})
    out = []
    for i in ET.fromstring(trae(u)).iter("item"):
        medio = (i.findtext("source") or "").strip(); t = (i.findtext("title") or "").strip()
        t = t.removesuffix(" - " + medio); url = i.findtext("link") or ""
        if t and url.startswith("https://"):
            out.append([t[:180], medio[:40], url, parsedate_to_datetime(i.findtext("pubDate")).date().isoformat()])
    return out


def nombra(t, eq):
    t = F.llano(t); n = F.llano(eq)
    ws = [w for w in n.split() if w not in F.SOBRA | {"real", "sporting", "racing", "athletic", "atletico", "los", "new", "la", "san"}]
    return n in t or any(re.search(rf"\b{w}\b", t) for w in ws if len(w) > 3)


def noticias(p):
    a, b = p["nom"]
    vistos, out = [], []
    for t in titulares(f'("{a}" OR "{b}") ({PALABRAS})', 4):
        ea, eb = nombra(t[0], a), nombra(t[0], b)
        if p["liga"] and re.search(r"\bNBA\b|\bNFL\b|basket|baloncesto", " ".join(t[:2]), re.I):
            continue
        if RUIDO.search(t[0]) or not INTERES.search(t[0]) or not (ea or eb):
            continue
        # fuera lo que habla del partido anterior: publicado antes de jugarlo, o que nombra a aquel rival y no al próximo
        if not (ea and eb) and any(u and (t[3] < u[0]["fecha"] or nombra(t[0], u[0]["rival"])) for e, u in zip((ea, eb), p["ult"]) if e):
            continue
        ws = set(F.llano(t[0]).split())
        if all(len(ws & v) / len(ws | v) < 0.5 for v in vistos):   # la misma noticia en varios medios, una vez
            vistos.append(ws); out.append(t)
    return sorted(out, key=lambda t: t[3], reverse=True)[:5]


INGLESAS = ("E0", "E1", "E2", "E3")


def designaciones(hoy, avisos):
    """[(local, visitante, árbitro, enlace)] de las ligas inglesas, según los anuncios de la Premier y de la EFL."""
    def premier():
        pide = lambda r: json.loads(trae("https://footballapi.pulselive.com/" + r))
        fs = pide("football/fixtures?comps=1&page=0&pageSize=40&sort=asc&statuses=U&altIds=true")["content"]
        ids = {f["altIds"]["opta"].lstrip("g"): [t["team"]["name"] for t in f["teams"]] for f in fs if f.get("altIds", {}).get("opta")}
        out = []
        for h in sorted(pide("search/PremierLeague/?terms=referee%20appointments%20Matchweek&type=text&size=20&start=0&fullObjectResponse=true")["hits"]["hit"], key=lambda h: h["response"]["date"]):
            r = h["response"]
            if "referee appointments" in r["title"].lower() and r["date"][:10] >= (hoy - dt.timedelta(days=12)).isoformat():
                # cada partido es una ficha con su número, y detrás va el párrafo con los árbitros
                for trozo in r["body"].split('data-match-reference="')[1:]:
                    a = re.search(r"Referee:?\s*</strong>\s*:?\s*([^.<(]+)", trozo)
                    if a and trozo.split('"')[0] in ids:
                        out.append((*ids[trozo.split('"')[0]], a[1].strip(), f"https://www.premierleague.com/en/news/{r['id']}"))
        return out

    def efl():
        web = "https://www.efl.com"; out = []
        fecha = lambda u: dt.datetime.strptime("/".join(u.split("/")[2:5]), "%Y/%B/%d").date()
        for u in sorted(set(re.findall(r"/news/20\d\d/[a-z]+/\d+/[^\"\\?\s<]*referee-appointment[^\"\\?\s<]*", trae(web + "/category/match-officials/").decode("utf-8", "replace"))), key=fecha):   # si se repite un partido, manda el último anuncio
            if fecha(u) >= hoy - dt.timedelta(days=12):
                t = html.unescape(trae(web + u).decode("utf-8", "replace").replace("\\u002F", "/").replace("\\u003C", "<").replace("\\u003E", ">"))
                out += [(l.strip(), v.strip(), q.strip(), web + u)
                        for l, v, q in re.findall(r"<h5>([^<]+?) v ([^<(]+?)\s*(?:\([^<]*)?</h5>(?:\\n|\s)*<p>(?:\s|<br ?/?>)*Referee: ([^<\\]+)", t)]
        return out
    r = en_paralelo(lambda f: f(), (premier, efl), avisos, "Designaciones inglesas")
    return [x for v in r.values() for x in v]


def pon_designaciones(ps, lista):
    """Apunta en cada partido el árbitro anunciado: p["desig"] = (nombre, enlace)."""
    eq = {e for p in ps if p["div"] in INGLESAS for e in (p["local"], p["visit"])}
    quien = {(F.empareja(l, eq), F.empareja(v, eq)): (a, u) for l, v, a, u in lista}
    for p in ps:
        if p["div"] in INGLESAS and (p["local"], p["visit"]) in quien:
            p["desig"] = quien[p["local"], p["visit"]]


def noticia_arbitro(p, conocidos=()):
    a, b = p["nom"]
    if conocidos:   # ligas británicas: la prensa es inglesa y solo vale el titular que nombra a un árbitro del histórico
        for t in titulares(f'referee "{a}" "{b}"', 6, "en-GB"):
            if nombra(t[0], a) and nombra(t[0], b) and arbitro_en(t[0], conocidos):
                return t
        return []
    for t in titulares(f'árbitro "{a}" "{b}"', 6):
        if re.search(r"[áa]rbitr|colegiad|dirigir|pitar", t[0], re.I) and nombra(t[0], a) and nombra(t[0], b):
            return t
    return []


def arbitro_en(titular, conocidos):
    """Árbitro del histórico ("P Tierney") que sale en el titular con nombre y apellido ("Paul Tierney"), si solo hay uno.
    El apellido solo no basta: hay árbitros que se apellidan England o Jones."""
    t = re.sub(r"(,|;| and| y)[^,;]*\bvar\b.*", "", F.llano(re.sub(r"[,;]", " , ", titular).replace(" , ", " zzz ")).replace("zzz", ","))
    r = [a for a in conocidos if re.search(rf"\b{F.llano(a)[0]}\w* {re.escape(F.llano(a).split()[-1])}\b", t)]
    # si el titular habla de varios partidos ("Barrott para el United, Paul Tierney para el City") no se sabe de cuál es cada uno
    otros = [a for a in conocidos if a not in r and len(a.split()[-1]) > 3 and re.search(rf"\b{re.escape(F.llano(a).split()[-1])}\b", t)]
    return r[0] if len(r) == 1 and not [a for a in otros if a.split()[-1] != r[0].split()[-1]] else None


# ---------- números de cada equipo ----------
def cifras(ps, hoy):
    """{equipo: números de esta temporada en su liga}, a favor y en contra: total y solo en casa ("c") o fuera ("f")."""
    ini = dt.date(hoy.year - (hoy.month < 7), 7, 1)
    ps = [p for p in ps if ini <= p["fecha"] < hoy]
    eq = {}
    for p in ps:
        for i, l in enumerate(("local", "visit")):
            eq.setdefault(p[l], []).append((i, p))
    def bloque(xs):
        n = len(xs)
        if not n:
            return None
        g = [(p["goles"][i], p["goles"][1 - i]) for i, p in xs]
        des = [float(p["raw"].get("HTHG") or 0) + float(p["raw"].get("HTAG") or 0) for _, p in xs]
        pct = lambda f: round(100 * sum(map(f, g)) / n)
        return {"n": n, "gep": [sum(a > b for a, b in g), sum(a == b for a, b in g), sum(a < b for a, b in g)],
                "m": {s: [round(sum(p[s][i] for i, p in xs) / n, 2), round(sum(p[s][1 - i] for i, p in xs) / n, 2)] for s in M.STATS},
                "p": [pct(lambda x: sum(x) > 1.5), pct(lambda x: sum(x) > 2.5), pct(lambda x: sum(x) > 3.5), pct(lambda x: min(x) > 0), pct(lambda x: x[1] == 0),
                      pct(lambda x: x[0] == 0), round(100 * sum(d > 0 for d in des) / n)]}
    tab = sorted(eq, key=lambda e: (-sum(3 * (p["goles"][i] > p["goles"][1 - i]) + (p["goles"][0] == p["goles"][1]) for i, p in eq[e]),
                                    -sum(p["goles"][i] - p["goles"][1 - i] for i, p in eq[e]), -sum(p["goles"][i] for i, p in eq[e])))
    return {e: {"pos": tab.index(e) + 1, "de": len(tab), "pts": sum(3 * (p["goles"][i] > p["goles"][1 - i]) + (p["goles"][0] == p["goles"][1]) for i, p in xs),
                "t": bloque(xs), "c": bloque([x for x in xs if x[0] == 0]), "f": bloque([x for x in xs if x[0] == 1])} for e, xs in eq.items()}


def duelos(ps, a, b):
    """Partidos de liga entre los dos en las dos últimas temporadas."""
    return [[p["fecha"].isoformat(), p["local"], p["visit"], *map(int, p["goles"]), int(sum(p["corners"])), int(sum(p["tarjetas"]))]
            for p in reversed(ps) if {p["local"], p["visit"]} == {a, b}][:4]


# ---------- todo junto ----------
def reune(partidos, historico, hoy, avisos):
    """Pone p["arb"] (para el modelo) y devuelve {clave del partido: contexto}."""
    ahora = dt.datetime.now(F.MADRID)
    ps = [p for p in partidos if ahora - dt.timedelta(hours=3) < p["hora"] < ahora + dt.timedelta(days=DIAS)]
    ps.sort(key=lambda p: (-(p.get("imp") or 3) // 3, p["hora"]))   # si no da para todos, antes los importantes
    eventos(ps, avisos)
    con = [p for p in ps if p["espn"]]
    eqs = {t["id"] for p in con for t in p["espn"][2:4]}
    ult = en_paralelo(lambda x: ultimos(x, hoy), sorted(eqs), avisos, "Últimos partidos de ESPN")
    ped = [u["id"] for p in con for t in p["espn"][2:4] for u in ult.get(t["id"], [])]
    fich = fichas(ped, avisos)
    fuentes = {"E0": bajas_premier} if any(p["div"] == "E0" for p in con) else {}
    baj = en_paralelo(lambda k: fuentes[k](), list(fuentes), avisos, "Bajas")
    for i, p in enumerate(ps):
        p["nom"] = tuple(t.get("shortDisplayName") if len(t.get("shortDisplayName") or "") > 5 else t["displayName"]
                         for t in p["espn"][2:4]) if p["espn"] else (p["local"], p["visit"])
        p["ult"] = [ult.get(t["id"]) for t in p["espn"][2:4]] if p["espn"] else [None, None]
    idx = range(len(ps))
    nots = en_paralelo(lambda i: noticias(ps[i]), idx[:MAX_NOTICIAS], avisos, "Noticias", 3)
    cuentas = {d: M.cuenta_arbitros(historico[d]) for d in {p["div"] for p in ps if p["div"]} | ({*INGLESAS} & {*historico} if any(p["div"] in INGLESAS for p in ps) else set())
               if any((q["raw"].get("Referee") or "").strip() for q in historico[d][-50:])}
    tabla = {d: M.arbitros(c) for d, c in cuentas.items()}
    # los ingleses pitan en las cuatro categorías: si en una tienen pocos partidos, valen los de todas
    suma = {}
    for d in {*INGLESAS} & {*cuentas}:
        for a, t in cuentas[d].items():
            suma[a] = [x + y for x, y in zip(suma.get(a, [0] * 8), t)]
    for d in {*INGLESAS} & {*tabla}:
        tabla[d] |= {a: v for a, v in M.arbitros(suma).items() if tabla[d].get(a, (0,))[0] < M.MIN_ARBITRO}
    if any(p["div"] in INGLESAS for p in ps):
        pon_designaciones(ps, designaciones(hoy, avisos))
    ruta = os.path.join(F.CACHE, "contexto.json")   # si hoy falla Google News, valen los titulares de la vez anterior
    antes = {}
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            antes = json.load(f)["partidos"]
    # primero las ligas con estadísticas de árbitros, que son las que cambian las probabilidades; lo ya sabido no se vuelve a buscar
    faltan = sorted((i for i in idx if not ps[i].get("arbitro") and not ps[i].get("desig") and (ps[i]["div"] in GRANDES or ps[i]["div"] in tabla or not ps[i]["div"])
                     and not arbitro_en((antes.get(clave(ps[i]), {}).get("arbn") or [""])[0], tabla.get(ps[i]["div"], ()))),
                    key=lambda i: (ps[i]["hora"].date() > hoy + dt.timedelta(days=1), ps[i]["div"] not in tabla))
    narb = en_paralelo(lambda i: noticia_arbitro(ps[i], tabla.get(ps[i]["div"], ())), faltan[:40], avisos, "Árbitros", 3)
    cif, out = {}, {}
    def numeros(nombre, div):
        for d in [div] if div else [x for x in historico if historico[x]]:
            if d not in cif:
                cif[d] = cifras(historico[d], hoy)
            e = nombre if nombre in cif[d] else None if div else F.empareja(nombre, cif[d], estricto=True)
            if e:
                return {**cif[d][e], "liga": F.LIGAS[d]}
    for i, p in enumerate(ps):
        c = {}; viejo = antes.get(clave(p), {})
        if i not in nots and viejo.get("not"):
            nots[i] = viejo["not"]
        if not narb.get(i) and viejo.get("arbn"):
            narb[i] = viejo["arbn"]
        if p["espn"]:
            liga, ev, *ts, campo = p["espn"]
            c["espn"] = [liga, ev]; c["campo"] = campo
            for lado, t in zip("LV", ts):
                u = ult.get(t["id"], [])
                b = baj.get(p["div"] or p["liga"], {})
                n = max(b, key=lambda k: parecido(k, t["displayName"]), default=None)
                b = b[n] if n and parecido(n, t["displayName"]) > 0.7 else []
                no = [x[0] for x in b if x[1] not in ("En duda",)]
                o, aus = once(t["id"], u, fich, no)
                ya = {F.llano(x[0]).split()[-1] for x in b}
                c[lado] = {"xi": o, "bajas": (b + [x for x in aus if F.llano(x[0]).split()[-1] not in ya])[:14],
                           "ult": [[x["fecha"], x["rival"], int(x["casa"]), int(x["a"]), int(x["b"])] for x in u],
                           "desc": (p["hora"].date() - dt.date.fromisoformat(u[0]["fecha"])).days if u else None}
        if not p.get("menor") or p["div"]:
            n = {l: numeros(p[k], p["div"]) for l, k in (("L", "local"), ("V", "visit"))}
            if any(n.values()):
                c["num"] = n
            if p["div"]:
                c["h2h"] = duelos(historico[p["div"]], p["local"], p["visit"])
        t = tabla.get(p["div"])
        nombre, enlace = p.get("arbitro"), None
        if p.get("desig"):   # el anuncio oficial manda; en el histórico sale como "P Tierney"
            nombre, enlace = p["desig"]
            nombre = arbitro_en(nombre, t or ()) or nombre
        if narb.get(i):
            c["arbn"] = narb[i]
            if t and not nombre:
                nombre, enlace = arbitro_en(narb[i][0], t), narb[i][2]
        if not nombre and viejo.get("arb"):   # la fuente de hoy ha fallado: vale lo que se sabía
            nombre, enlace = viejo["arb"]["n"], viejo["arb"].get("u")
        if nombre:
            c["arb"] = {"n": nombre}
            if t and nombre in t:
                if t[nombre][0] >= M.MIN_ARBITRO:
                    p["arb"] = t[nombre]
                q = [x["raw"] for x in historico[p["div"]] if (x["raw"].get("Referee") or "").strip()]
                c["arb"] |= {"d": [round(x, 2) for x in t[nombre]], "u": enlace,
                             "m": [round(sum(float(x[a]) + float(x[b]) for x in q) / len(q), 2) for a, b in (("HY", "AY"), ("HR", "AR"), ("HF", "AF"))]}
        elif t:
            c["arbs"] = 1   # hay estadísticas de los árbitros de esta liga, pero aún no se sabe quién pita
        if nots.get(i):
            c["not"] = nots[i]
        out[clave(p)] = c
    todo = {"generado": ahora.isoformat(timespec="minutes"), "partidos": out}
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(todo, f, ensure_ascii=False, separators=(",", ":"))
    return todo


def jugadores(p, c):
    """De los jugadores con cuota, quién no va a jugar, quién es duda y quién no sale en el once probable."""
    out = {"no": [], "duda": [], "banca": []}
    bajas = [(set(F.llano(b[0]).split()), b[1]) for l in "LV" for b in c.get(l, {}).get("bajas", [])]
    onces = [c[l]["xi"]["once"] for l in "LV" if c.get(l, {}).get("xi")]
    xi = [set(F.llano(j[0]).split()) for o in onces for j in o]
    for q in sorted({k[1] for k in p["cuotas"] if k[0].startswith("j:")}):
        n = set(F.llano(q).split())
        # basta el apellido solo si la lista de bajas no trae más ("De Ligt"); si trae nombre, tienen que coincidir los dos
        igual = lambda x: len(x & n) >= 2 or bool(x) and x <= n
        e = next((e for x, e in bajas if igual(x)), None)
        if e:
            out["duda" if e in ("En duda", "Sanción posible") else "no"].append(q)
        elif len(onces) == 2 and not any(igual(x) for x in xi):
            out["banca"].append(q)
    return {k: v for k, v in out.items() if v}


def clave(p):
    return f"{p['local']}|{p['visit']}|{p['hora'].date().isoformat()}"


def main():
    import diario as D
    ahora = dt.datetime.now(F.MADRID); avisos = []
    with open(os.path.join(D.WEB, "datos.json"), encoding="utf-8") as f:
        ps = json.load(f)["partidos"]
    for p in ps:
        p["hora"] = dt.datetime.fromisoformat(p["hora"])
    c = reune(ps, F.historico(ahora.date(), avisos), ahora.date(), avisos)
    D.escribe("contexto.json", c)
    print(len(c["partidos"]), "partidos con contexto"); print("\n".join(avisos))


if __name__ == "__main__":
    main()
