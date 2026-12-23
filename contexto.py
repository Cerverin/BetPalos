"""Lo que rodea a cada partido: onces probables, bajas, árbitro, racha, descanso y titulares  ->  web/contexto.json
Uso suelto: python3 -I contexto.py (lo actualiza sin gastar cupo de OddsPapi). Si una fuente falla, el partido sale sin ese dato."""
import sys, os, re, json, gzip, difflib, urllib.parse, urllib.request, datetime as dt, xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modelo as M, fuentes as F

ESPN = "https://site.api.espn.com/apis/site/v2/sports/"
LIGA = {"SP1": "esp.1", "E0": "eng.1", "I1": "ita.1", "D1": "ger.1", "F1": "fra.1", "SP2": "esp.2", "E1": "eng.2", "P1": "por.1",
        "N1": "ned.1", "B1": "bel.1", "T1": "tur.1", "G1": "gre.1", "SC0": "sco.1", "I2": "ita.2", "D2": "ger.2", "F2": "fra.2",
        "Champions League": "uefa.champions", "Europa League": "uefa.europa", "Conference League": "uefa.europa.conf",
        "Copa del Rey": "esp.copa_del_rey", "Nations League": "uefa.nations"}
GRANDES = {"SP1", "E0", "I1", "D1", "F1"}
DIAS, ULTIMOS, MAX_FICHAS, MAX_NOTICIAS = 5, 5, 320, 60


def trae(url):
    q = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; tipster-diario)"})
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
        if p["deporte"] == "futbol":
            s = LIGA.get(p["div"]) or LIGA.get(p["liga"])
            return s and "soccer/" + s
        return {"NBA": "basketball/nba", "NFL": "football/nfl"}.get(p["liga"])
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


def ultimos(ruta, eq, hoy):
    """Últimos partidos oficiales de un equipo, el más reciente primero."""
    base = "soccer/all" if ruta.startswith("soccer") else ruta
    out = []
    for e in espn(f"{base}/teams/{eq}/schedule").get("events", []):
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


def ficha(ruta, ev):
    """Resumen de un partido jugado: alineación y números de cada jugador. Se guarda, porque ya no cambia."""
    s = espn(f"{ruta}/summary?event={ev}")
    out = {}
    if ruta.startswith("soccer"):
        for r in s.get("rosters", []):
            js = []
            for j in r.get("roster", []):
                v = {x["name"]: x.get("value") or 0 for x in j.get("stats", [])}
                js.append([j["athlete"]["displayName"], linea(j["position"]["abbreviation"]), int(j["starter"]),
                           *(int(v.get(k, 0)) for k in ("totalGoals", "totalShots", "shotsOnTarget", "foulsCommitted", "yellowCards", "redCards"))])
            if js:
                out[r["team"]["id"]] = [r.get("formation"), js]
    else:
        for r in s.get("boxscore", {}).get("players", []):
            t = r["statistics"][0]; ks = t["names"]
            js = [[j["athlete"]["displayName"], 0, int(bool(j.get("starter"))),
                   *(j["stats"][ks.index(k)] for k in ("MIN", "PTS", "REB", "AST"))]
                  for j in t["athletes"] if j.get("stats")]
            out[r["team"]["id"]] = [None, js]
    return out


def fichas(pedidas, avisos):
    f = os.path.join(F.CACHE, "fichas.json")
    guarda = {}
    if os.path.exists(f):
        with open(f, encoding="utf-8") as h:
            guarda = json.load(h)
    faltan = [x for x in dict.fromkeys(pedidas) if x[1] not in guarda]
    if len(faltan) > MAX_FICHAS:
        avisos.append(f"Alineaciones: {len(faltan) - MAX_FICHAS} partidos quedan para la próxima actualización")
    nuevas = en_paralelo(lambda x: ficha(*x), faltan[:MAX_FICHAS], avisos, "Alineaciones de ESPN", 10)
    usadas = {x[1] for x in pedidas}
    guarda = {k: v for k, v in guarda.items() if k in usadas} | {x[1]: v for x, v in nuevas.items()}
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


def quinteto(eq, ult, fich, fuera):
    js, n = {}, 0
    for i, u in enumerate(ult):
        f = fich.get(u["id"], {}).get(eq)
        if not f:
            continue
        n += 1
        for nom, _, tit, *v in f[1]:
            x = js.setdefault(nom, {"w": 0, "tit": 0, "n": 0, "v": [0] * 4})
            x["w"] += 0.85 ** i * tit; x["tit"] += tit; x["n"] += 1
            x["v"] = [a + float(b if re.fullmatch(r"[\d.]+", str(b)) else 0) for a, b in zip(x["v"], v)]
    no = {F.llano(a) for a in fuera}
    xi = sorted((k for k in js if js[k]["tit"] and F.llano(k) not in no), key=lambda k: -js[k]["w"])[:5]
    return {"de": n, "forma": None, "once": [[k, 0, js[k]["tit"], *(round(v / js[k]["n"], 1) for v in js[k]["v"])] for k in xi]} if n > 1 and xi else None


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


def bajas_usa(ruta):
    est = {"Out": "Baja", "Doubtful": "Muy dudoso", "Questionable": "En duda", "Day-To-Day": "En duda", "Suspension": "Sanción", "Injured Reserve": "Lesión larga"}
    out = {}
    for t in espn(ruta + "/injuries")["injuries"]:
        js = {}
        for i in t["injuries"]:
            d = i.get("details") or {}
            e = est.get(i.get("status"))
            if e and i["athlete"]["displayName"] not in js:
                v = d.get("returnDate")
                js[i["athlete"]["displayName"]] = [i["athlete"]["displayName"], e, ", ".join(filter(None, (
                    parte(d.get("type")), f"vuelve hacia el {int(v[8:10])} {list(MESES.values())[int(v[5:7]) - 1]}" if v and e != "En duda" else "")))]
        orden = list(est.values())
        out[t["displayName"]] = sorted(js.values(), key=lambda x: orden.index(x[1]))
    return out


# ---------- Google News ----------
PALABRAS = "lesión OR baja OR duda OR convocatoria OR sancionado OR alineación OR rotaciones"
INTERES = re.compile(r"lesi|\bbajas?\b|\bdudas?\b|sanci|convoca|alineaci|\bonces?\b|rotaci|descans|regres|vuelve|recupera|expuls|dimi|destitu|cesad|entrenador|ausen|parte médico|se pierde|operad|roja|injur|doubt|suspend|lineup|return", re.I)
RUIDO = re.compile(r"en vivo|en directo|dónde ver|donde ver|online|horario|cuotas|apuesta|apostar|pron[oó]stico|gratis|stream|entradas|resultados|\btv\b|fantasy|biwenger|comunio|\bfemenin|\bsub-?\d\d|juvenil|temporada baja|baja el valor|\bcantera", re.I)


def titulares(q, dias):
    u = "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": f"{q} when:{dias}d", "hl": "es", "gl": "ES", "ceid": "ES:es"})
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
    extra = "" if p["deporte"] == "futbol" else " " + {"NBA": "NBA", "NFL": "NFL"}.get(p["liga"], "baloncesto")
    vistos, out = [], []
    for t in titulares(f'("{a}" OR "{b}") ({PALABRAS}){extra}', 4):
        ea, eb = nombra(t[0], a), nombra(t[0], b)
        if p["deporte"] == "futbol" and re.search(r"\bNBA\b|\bNFL\b|basket|baloncesto", " ".join(t[:2]), re.I):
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


def noticia_arbitro(p):
    a, b = p["nom"]
    for t in titulares(f'árbitro "{a}" "{b}"', 6):
        if re.search(r"[áa]rbitr|colegiad|dirigir|pitar", t[0], re.I) and nombra(t[0], a) and nombra(t[0], b):
            return t
    return []


def arbitro_en(titular, conocidos):
    """Árbitro del histórico ("P Tierney") cuyo apellido sale en el titular, si solo hay uno."""
    t = F.llano(titular)
    r = [a for a in conocidos if len(a.split()[-1]) > 3 and re.search(rf"\b{re.escape(F.llano(a.split()[-1]))}\b", t)]
    return r[0] if len(r) == 1 else None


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
    ps.sort(key=lambda p: (p.get("menor") or p["deporte"] == "futbol" and p["div"] not in GRANDES and bool(p["div"]), p["hora"]))
    eventos(ps, avisos)
    con = [p for p in ps if p["espn"]]
    eqs = {(p["espn"][0], t["id"]) for p in con for t in p["espn"][2:4]}
    ult = en_paralelo(lambda x: ultimos(*x, hoy), sorted(eqs), avisos, "Últimos partidos de ESPN")
    ped = [("soccer/all" if p["espn"][0].startswith("soccer") else p["espn"][0], u["id"]) for p in con if p["deporte"] != "nfl"
           for t in p["espn"][2:4] for u in ult.get((p["espn"][0], t["id"]), [])]
    fich = fichas(ped, avisos)
    fuentes = {"E0": bajas_premier} if any(p["div"] == "E0" for p in con) else {}
    fuentes |= {l: (lambda r=r: bajas_usa(r)) for l, r in (("NBA", "basketball/nba"), ("NFL", "football/nfl")) if any(p["liga"] == l for p in con)}
    baj = en_paralelo(lambda k: fuentes[k](), list(fuentes), avisos, "Bajas")
    for i, p in enumerate(ps):
        p["nom"] = tuple(t.get("shortDisplayName") if p["deporte"] == "futbol" and len(t.get("shortDisplayName") or "") > 5 else t["displayName"]
                         for t in p["espn"][2:4]) if p["espn"] else (p["local"], p["visit"])
        p["ult"] = [ult.get((p["espn"][0], t["id"])) for t in p["espn"][2:4]] if p["espn"] else [None, None]
    idx = range(len(ps))
    nots = en_paralelo(lambda i: noticias(ps[i]), idx[:MAX_NOTICIAS], avisos, "Noticias", 3)
    narb = en_paralelo(lambda i: noticia_arbitro(ps[i]), [i for i in idx if ps[i]["deporte"] == "futbol" and not ps[i].get("arbitro")
                                                         and (ps[i]["div"] in GRANDES or not ps[i]["div"])][:30], avisos, "Árbitros", 3)
    tabla = {d: M.arbitros(historico[d], hoy) for d in {p["div"] for p in ps if p["div"]}
             if any((q["raw"].get("Referee") or "").strip() for q in historico[d][-50:])}
    ruta = os.path.join(F.CACHE, "contexto.json")   # si hoy falla Google News, valen los titulares de la vez anterior
    antes = {}
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            antes = json.load(f)["partidos"]
    cif, out = {}, {}
    def numeros(nombre, div):
        for d in [div] if div else [x for x in historico if historico[x]]:
            if d not in cif:
                cif[d] = cifras(historico[d], hoy)
            e = nombre if nombre in cif[d] else None if div else F.empareja(nombre, cif[d])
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
                u = ult.get((liga, t["id"]), [])
                b = baj.get(p["div"] or p["liga"], {})
                n = max(b, key=lambda k: parecido(k, t["displayName"]), default=None)
                b = b[n] if n and parecido(n, t["displayName"]) > 0.7 else []
                no = [x[0] for x in b if x[1] not in ("En duda",)]
                o, aus = (once if p["deporte"] == "futbol" else lambda *a: (quinteto(*a), []))(t["id"], u, fich, no) if p["deporte"] != "nfl" else (None, [])
                ya = {F.llano(x[0]).split()[-1] for x in b}
                c[lado] = {"xi": o, "bajas": (b + [x for x in aus if F.llano(x[0]).split()[-1] not in ya])[:14],
                           "ult": [[x["fecha"], x["rival"], int(x["casa"]), int(x["a"]), int(x["b"])] for x in u],
                           "desc": (p["hora"].date() - dt.date.fromisoformat(u[0]["fecha"])).days if u else None}
        if p["deporte"] == "futbol" and not p.get("menor"):
            n = {l: numeros(p[k], p["div"]) for l, k in (("L", "local"), ("V", "visit"))}
            if any(n.values()):
                c["num"] = n
            if p["div"]:
                c["h2h"] = duelos(historico[p["div"]], p["local"], p["visit"])
        t = tabla.get(p["div"])
        nombre, enlace = p.get("arbitro"), None
        if narb.get(i):
            c["arbn"] = narb[i]
            if t and not nombre:
                nombre, enlace = arbitro_en(narb[i][0], t), narb[i][2]
        if nombre:
            c["arb"] = {"n": nombre}
            if t and nombre in t:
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
        elif p["deporte"] == "futbol" and len(onces) == 2 and not any(igual(x) for x in xi):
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
