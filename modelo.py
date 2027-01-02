"""Modelo estadístico: de los partidos jugados a la probabilidad de cada mercado."""
import csv, re, math, datetime as dt
from collections import defaultdict

# estadística: (columna local, columna visitante)
STATS = {
    "goles": ("FTHG", "FTAG"), "tiros": ("HS", "AS"), "puerta": ("HST", "AST"),
    "faltas": ("HF", "AF"), "corners": ("HC", "AC"), "tarjetas": ("HY", "AY"),
}
VIDA_MEDIA = 200      # días en los que un partido pierde la mitad de su peso
PARTIDOS_BASE = 8     # partidos "de media de liga" que se suman a cada equipo


def fecha(s):
    s = s.strip()
    if "-" in s:
        return dt.date.fromisoformat(s[:10])
    d, m, a = s.split("/")
    a = int(a)
    return dt.date(a + 2000 if a < 100 else a, int(m), int(d))


def leer_csv(ruta):
    out = []
    with open(ruta, encoding="utf-8-sig", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            try:
                p = {"fecha": fecha(r["Date"]), "local": r["HomeTeam"], "visit": r["AwayTeam"]}
                for k, (h, a) in STATS.items():
                    p[k] = (float(r[h]), float(r[a]))
                # las rojas cuentan como una tarjeta más
                p["tarjetas"] = (p["tarjetas"][0] + float(r["HR"] or 0),
                                 p["tarjetas"][1] + float(r["AR"] or 0))
            except (KeyError, ValueError, TypeError, AttributeError):
                continue
            p["raw"] = r
            out.append(p)
    return sorted(out, key=lambda p: p["fecha"])


# Mercados en los que pesa quién pita. Sin sus números no se recomiendan. La web tiene la misma expresión (`PITA`).
PITA = re.compile(r"tarjetas|faltas|bookings|card|foul|penal")
MIN_ARBITRO = 5         # con menos partidos suyos es como no saber quién es
PARTIDOS_ARBITRO = 15   # partidos "normales" que se suman a cada árbitro; con 15 es como mejor predice (3.408 partidos)


def cuenta_arbitros(partidos):
    """{árbitro: sumas de sus partidos}: partidos, amarillas, rojas, faltas, y tarjetas y faltas reales y esperadas."""
    out, mods = {}, {}
    for p in partidos:
        a = (p["raw"].get("Referee") or "").strip()
        if not a:
            continue
        mes = p["fecha"].replace(day=1)
        if mes not in mods:
            mods[mes] = Modelo(partidos, mes)
        m = mods[mes]
        t = out.setdefault(a, [0, 0, 0, 0, 0, 0, 0, 0])
        t[0] += 1
        t[1] += float(p["raw"]["HY"]) + float(p["raw"]["AY"]); t[2] += float(p["raw"]["HR"]) + float(p["raw"]["AR"])
        t[3] += sum(p["faltas"])
        if min(m.n[p["local"]], m.n[p["visit"]]) >= 5:
            t[4] += sum(p["tarjetas"]); t[5] += sum(m.media("tarjetas", p["local"], p["visit"]))
            t[6] += sum(p["faltas"]); t[7] += sum(m.media("faltas", p["local"], p["visit"]))
    return out


def arbitros(cuentas):
    """{árbitro: (partidos, amarillas, rojas, faltas, factor de tarjetas, factor de faltas)}. El factor compara lo que
    pita con lo que se esperaba de los equipos que le tocaron, no con la media a secas."""
    kt, kf = PARTIDOS_ARBITRO * 4, PARTIDOS_ARBITRO * 22
    return {a: (t[0], t[1] / t[0], t[2] / t[0], t[3] / t[0], (t[4] + kt) / (t[5] + kt), (t[6] + kf) / (t[7] + kf))
            for a, t in cuentas.items()}


class Modelo:
    """Fuerza de ataque y defensa de cada equipo por estadística, con más peso a lo reciente."""

    def __init__(self, partidos, hoy):
        self.n = defaultdict(int)
        self.mu, self.att, self.dfn = {}, {}, {}
        jug = [(p, 0.5 ** ((hoy - p["fecha"]).days / VIDA_MEDIA)) for p in partidos if p["fecha"] < hoy]
        for p, _ in jug:
            self.n[p["local"]] += 1
            self.n[p["visit"]] += 1
        W = sum(w for _, w in jug) or 1
        for s in STATS:
            mh = sum(p[s][0] * w for p, w in jug) / W
            ma = sum(p[s][1] * w for p, w in jug) / W
            self.mu[s] = (mh, ma)
            att, dfn = defaultdict(lambda: 1.0), defaultdict(lambda: 1.0)
            for _ in range(6):
                na, da, nd, dd = (defaultdict(float) for _ in range(4))
                for p, w in jug:
                    h, a = p["local"], p["visit"]
                    na[h] += w * p[s][0]; da[h] += w * mh * dfn[a]
                    na[a] += w * p[s][1]; da[a] += w * ma * dfn[h]
                    nd[a] += w * p[s][0]; dd[a] += w * mh * att[h]
                    nd[h] += w * p[s][1]; dd[h] += w * ma * att[a]
                k = PARTIDOS_BASE * (mh + ma) / 2
                att = defaultdict(lambda: 1.0, {t: (na[t] + k) / (da[t] + k) for t in da})
                dfn = defaultdict(lambda: 1.0, {t: (nd[t] + k) / (dd[t] + k) for t in dd})
            self.att[s], self.dfn[s] = dict(att), dict(dfn)

    def media(self, s, local, visit):
        mh, ma = self.mu[s]
        a, d = self.att[s], self.dfn[s]
        x = mh * a.get(local, 1) * d.get(visit, 1), ma * a.get(visit, 1) * d.get(local, 1)
        if s == "goles":
            # los tiros a puerta predicen goles mejor que los propios goles: mitad y mitad
            g, t = self.mu["goles"], self.mu["puerta"]
            y = self.media("puerta", local, visit)
            x = tuple(0.5 * x[i] + 0.5 * y[i] * g[i] / t[i] for i in (0, 1))
        return x


# varianza / media medida en los totales y en cada equipo (ver validar.py)
DISP_TOTAL = {"goles": 1.0, "tiros": 1.3, "puerta": 1.05, "faltas": 1.2, "corners": 1.2, "tarjetas": 1.1}
DISP_EQUIPO = {"goles": 1.0, "tiros": 1.65, "puerta": 1.1, "faltas": 1.05, "corners": 1.42, "tarjetas": 1.0,
               "paradas": 1.2}


def dist(media, disp, n=70):
    """Poisson, o binomial negativa cuando hay más dispersión que en una Poisson."""
    media = max(media, 0.05)
    if disp <= 1.001:
        return [math.exp(-media + k * math.log(media) - math.lgamma(k + 1)) for k in range(n)]
    r, p = media / (disp - 1), 1 / disp
    return [math.exp(math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1)
                     + r * math.log(p) + k * math.log(1 - p)) for k in range(n)]


def con_arbitro(k, p, arb, peso):
    """Lleva a la probabilidad p de la casa lo que este árbitro se aparta de lo normal. Solo para contar tarjetas o faltas;
    en los mercados de comparar equipos o de penaltis no hay con qué ajustar y p se queda igual."""
    m, _, sel, l = k
    f = arb[5 if re.search("faltas|foul", m) else 4] ** peso
    if m == "j:cards":
        l = 0.5
    if l is None or l < 0 or sel not in ("mas", "menos", "si", "no") or "spreads" in m or "penal" in m or not 0 < p < 1:
        return p
    def pasa(media):
        d = dist(media, 1, 90); o = mas_de(d, l)
        return o / max(1e-9, 1 - d[int(l)]) if l % 1 == 0 else o
    q, a, b = p if sel in ("mas", "si") else 1 - p, 0.01, 60
    for _ in range(40):   # la media que da esa probabilidad
        c = (a + b) / 2
        a, b = (c, b) if pasa(c) < q else (a, c)
    q = pasa(a * f)
    return q if sel in ("mas", "si") else 1 - q


def mas_de(d, linea):
    return sum(v for k, v in enumerate(d) if k > linea)


LINEAS = {"goles": (1.5, 2.5, 3.5), "tiros": (19.5, 21.5, 23.5, 25.5, 27.5), "puerta": (6.5, 7.5, 8.5, 9.5),
          "faltas": (20.5, 22.5, 24.5, 26.5), "corners": (7.5, 8.5, 9.5, 10.5, 11.5),
          "tarjetas": (2.5, 3.5, 4.5, 5.5)}
LINEAS_EQ = {"goles": (0.5, 1.5), "tiros": (8.5, 10.5, 12.5, 14.5), "puerta": (2.5, 3.5, 4.5, 5.5),
             "faltas": (9.5, 11.5, 13.5), "corners": (3.5, 4.5, 5.5), "tarjetas": (0.5, 1.5, 2.5),
             "paradas": (1.5, 2.5, 3.5)}


def marcador(lh, la, n=11, rho=-0.06):
    ph, pa = dist(lh, 1, n), dist(la, 1, n)
    m = [[ph[i] * pa[j] for j in range(n)] for i in range(n)]
    m[0][0] *= 1 - lh * la * rho; m[0][1] *= 1 + lh * rho; m[1][0] *= 1 + la * rho; m[1][1] *= 1 - rho
    t = sum(map(sum, m))
    return [[v / t for v in f] for f in m]


def mercados(mod, local, visit, extra=(), arbitro=None):
    """{(mercado, equipo, selección, línea): probabilidad}. equipo: '' total, 'L' local, 'V' visitante."""
    P = {}
    med = {s: mod.media(s, local, visit) for s in STATS}
    if arbitro:
        for s, f in (("tarjetas", arbitro[4]), ("faltas", arbitro[5])):
            med[s] = tuple(x * f for x in med[s])
    M = marcador(*med["goles"])
    R = range(len(M))
    p1 = sum(M[i][j] for i in R for j in R if i > j)
    px = sum(M[i][i] for i in R)
    p2 = 1 - p1 - px
    P["1x2", "", "1", None], P["1x2", "", "X", None], P["1x2", "", "2", None] = p1, px, p2
    P["doble", "", "1X", None], P["doble", "", "12", None], P["doble", "", "X2", None] = p1 + px, p1 + p2, px + p2
    btts = sum(M[i][j] for i in R for j in R if i and j)
    P["ambos", "", "si", None], P["ambos", "", "no", None] = btts, 1 - btts

    def linea(s, eq, d, lineas):
        # además de las líneas habituales, las que ofrezcan las casas
        for l in {*lineas, *(k[3] for k in extra if k[0] == s and k[1] == eq)}:
            o = mas_de(d, l)
            if l % 1 == 0:   # línea entera: si sale justo devuelven, así que cuenta solo lo demás
                o /= max(1e-9, 1 - (d[int(l)] if 0 <= l < len(d) else 0))
            P[s, eq, "mas", l], P[s, eq, "menos", l] = o, 1 - o

    tot = [0.0] * 21
    for i in R:
        for j in R:
            tot[i + j] += M[i][j]
    linea("goles", "", tot, LINEAS["goles"])
    for s, (h, a) in med.items():
        if s != "goles":
            linea(s, "", dist(h + a, DISP_TOTAL[s]), LINEAS[s])
        linea(s, "L", dist(h, DISP_EQUIPO[s]), LINEAS_EQ[s])
        linea(s, "V", dist(a, DISP_EQUIPO[s]), LINEAS_EQ[s])
    # paradas del portero = tiros a puerta del rival menos sus goles
    med["paradas"] = (med["puerta"][1] - med["goles"][1], med["puerta"][0] - med["goles"][0])
    for eq, m in zip("LV", med["paradas"]):
        linea("paradas", eq, dist(m, DISP_EQUIPO["paradas"]), LINEAS_EQ["paradas"])
    return P, med


PROPIOS = {"1x2", "doble", "ambos", "drawnobet", "correctscore", "halftime-fulltime", "handicap", "handicap3", "cleansheet",
           "wintonil", "toscore", "oddeven", "toscoreinbh", "winbothh", "wineitherh", "highestscoringh", *STATS, "paradas"}


def sabe(clave):
    """¿Se puede resolver con los datos de football-data.co.uk? Lo demás se pregunta a OddsPapi."""
    m, _, per = clave[0].partition("@")
    return m in PROPIOS and (not per or per in ("p1", "p2") and m not in (set(STATS) | {"paradas"}) - {"goles"})


def acierto(clave, p):
    """¿Salió esta selección? p es un partido ya jugado. Devuelve True, False, "nula" o None si no se sabe."""
    if not sabe(clave):
        return None
    (s, eq, sel, l), per = clave, ""
    s, _, per = s.partition("@")
    fin = p["goles"]
    try:
        des = float(p["raw"]["HTHG"]), float(p["raw"]["HTAG"])
    except (KeyError, ValueError, TypeError):
        if per or s in ("halftime-fulltime", "toscoreinbh", "winbothh", "wineitherh", "highestscoringh"):
            return None
        des = 0, 0
    seg = fin[0] - des[0], fin[1] - des[1]
    gh, ga = {"p1": des, "p2": seg}.get(per, fin)
    signo = lambda g: "1" if g[0] > g[1] else "X" if g[0] == g[1] else "2"
    n = 0 if eq == "L" else 1
    si = lambda v: v == (sel == "si")
    if s == "1x2":
        return sel == signo((gh, ga))
    if s == "doble":
        return signo((gh, ga)) in sel
    if s == "drawnobet":
        return "nula" if gh == ga else sel == signo((gh, ga))
    if s == "correctscore":
        return sel == f"{gh:.0f}:{ga:.0f}"
    if s == "halftime-fulltime":
        return sel == signo(des) + "/" + signo(fin)
    if s == "handicap":
        v = (gh - ga if sel == "1" else ga - gh) + l
        return "nula" if v == 0 else v > 0
    if s == "handicap3":
        return sel == signo((gh + l, ga))
    if s == "ambos":
        return si(gh > 0 and ga > 0)
    if s == "cleansheet":
        return si((gh, ga)[1 - n] == 0)
    if s == "toscore":
        return si((gh, ga)[n] > 0)
    if s == "wintonil":
        return si((gh, ga)[n] > 0 and (gh, ga)[1 - n] == 0)
    if s == "toscoreinbh":
        return si(des[n] > 0 and seg[n] > 0)
    if s in ("winbothh", "wineitherh"):
        g = [signo(x) == "12"[n] for x in (des, seg)]
        return si(all(g) if s == "winbothh" else any(g))
    if s == "highestscoringh":
        a, b = (sum(des), sum(seg)) if not eq else (des[n], seg[n])
        return sel == ("1ST" if a > b else "X" if a == b else "2ND")
    if s == "oddeven":
        return (sel == "ODD") == ((gh + ga if not eq else (gh, ga)[n]) % 2 == 1)
    if s == "paradas":
        v = (max(0, p["puerta"][1] - fin[1]), max(0, p["puerta"][0] - fin[0]))
    else:
        v = (gh, ga) if s == "goles" else p[s]
    x = sum(v) if eq == "" else v[n]
    return "nula" if x == l else (x > l) == (sel == "mas")
