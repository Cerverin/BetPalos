"""Seguimiento de todas las recomendaciones: las guarda, las resuelve con los resultados y saca las estadísticas.
web/registro-AAAA-MM.json: {"sel": [selecciones sin repetir], "ap": [apuestas; "s" son las posiciones de sus selecciones]}
web/aciertos.json: el resumen que enseña la app."""
import os, re, glob, json, math, datetime as dt
import modelo as M, fuentes as F, contexto as X

ESPERA = 6   # días que se intenta resolver una selección; después queda "sin datos" y no cuenta en los porcentajes
JUGADOR = {"shots": "totalShots", "shotsongoal": "shotsOnTarget", "goals": "totalGoals", "assists": "goalAssists", "foulscommitted": "foulsCommitted", "saves": "saves"}
EQUIPO = {"corners": "wonCorners", "faltas": "foulsCommitted", "tiros": "totalShots", "puerta": "shotsOnTarget"}
CUENTA = {"corners": "corners", "bookings": "tarjetas", "shotsongoal": "puerta"}   # nombres de OddsPapi en los mercados de comparar equipos


def carga(web):
    reg = {}
    for f in sorted(glob.glob(os.path.join(web, "registro-*.json"))):
        with open(f, encoding="utf-8") as h:
            reg[os.path.basename(f)[9:16]] = json.load(h)
    return reg


def anota(reg, apuestas, partidos, ahora):
    """Guarda las apuestas publicadas que aún no estaban. La cuota y la probabilidad quedan como cuando salieron por primera vez."""
    dia = (ahora - dt.timedelta(hours=6)).date().isoformat()
    mes = reg.setdefault(dia[:7], {"sel": [], "ap": []})
    pos = {(x["local"], x["visit"], x["dia"], *x["k"]): i for i, x in enumerate(mes["sel"])}
    hay = {(b["dia"], b["g"], *b["s"]) for b in mes["ap"]}
    for b in apuestas:
        s = []
        for x in b["patas"]:
            p = partidos[x["partido"]]; k = tuple(x["k"])
            q = (p["local"], p["visit"], p["hora"].date().isoformat(), *k)
            if q not in pos:
                pos[q] = len(mes["sel"])
                mes["sel"].append({"k": list(k), "local": p["local"], "visit": p["visit"], "liga": p["liga"], "div": p["div"], "dia": q[2],
                                   "hora": p["hora"].isoformat(timespec="minutes"), "o": x["cuota"], "p": x["prob"], "id": p.get("id"),
                                   "ids": p.get("ids", {}).get(k), "espn": (p.get("espn") or (0, None))[1]})
            s.append(pos[q])
        s, os_ = zip(*sorted(zip(s, (x["cuota"] for x in b["patas"]))))
        if (dia, b["nombre"], *s) not in hay:
            hay.add((dia, b["nombre"], *s))
            mes["ap"].append({"dia": dia, "hora": ahora.isoformat(timespec="minutes"), "g": b["nombre"], "c": b["cuota"], "p": b["prob"],
                              "v": b["valor"], "s": list(s), "o": list(os_), "e": "pendiente"})


def partido_espn(ev):
    """Resultado y números de un partido acabado, con la misma forma que los de football-data.co.uk."""
    s = X.espn(f"soccer/all/summary?event={ev}")
    c = s["header"]["competitions"][0]; t = c["status"]["type"]
    if t["name"] in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED"):
        return {"anulado": True}
    if not t.get("completed"):
        return None
    eq = {x["homeAway"]: x for x in c["competitors"]}
    partes = [[float(y["displayValue"]) for y in eq[l].get("linescores", [])] for l in ("home", "away")]
    if min(map(len, partes)) < 2:
        return None
    # las apuestas valen para los 90 minutos: con prórroga, los números del partido entero no sirven
    r = {"goles": tuple(sum(x[:2]) for x in partes), "raw": {"HTHG": partes[0][0], "HTAG": partes[1][0]}, "jug": {}}
    if max(map(len, partes)) > 2:
        return r
    est = {x.get("homeAway"): {y["name"]: float(y["displayValue"]) for y in x.get("statistics", []) if re.fullmatch(r"\d+(\.\d+)?", str(y.get("displayValue")))}
           for x in s.get("boxscore", {}).get("teams", [])}
    a, b = est.get("home", {}), est.get("away", {})
    if a.get("totalShots", 0) + b.get("totalShots", 0) > 0:   # si no hay tiros, es que ESPN no lleva la cuenta en esa liga
        r |= {k: (a[n], b[n]) for k, n in EQUIPO.items() if n in a and n in b}
        if all(n in e for n in ("yellowCards", "redCards") for e in (a, b)):
            r["tarjetas"] = tuple(e["yellowCards"] + e["redCards"] for e in (a, b))
    for q in s.get("rosters", []):
        js = q.get("roster", [])
        if sum(bool(j.get("starter")) for j in js) == 11 and any(x.get("name") == "totalShots" for j in js for x in j.get("stats", [])):
            for j in js:
                v = {x["name"]: x.get("value") or 0 for x in j.get("stats", [])}
                r["jug"][j["athlete"]["displayName"]] = v if j.get("starter") or v.get("subIns") or v.get("appearances") else None
    return r


def sale(k, r):
    """¿Salió la selección k en el partido r? True, False, "nula" o None si no se puede saber."""
    if r.get("anulado"):
        return "nula"
    s, eq, sel, l = k
    if s.startswith("j:"):
        n = set(F.llano(eq).split())
        js = [v for q, v in r.get("jug", {}).items() if (x := set(F.llano(q).split())) and (x <= n or n <= x)]
        if len(js) != 1:
            return None
        if js[0] is None:
            return "nula"   # no jugó
        j = js[0]; s = s[2:]
        if s == "cards":
            return (j.get("yellowCards", 0) + j.get("redCards", 0) > 0) == (sel != "no")
        if s == "anytimegoalscorer":
            return (j.get("totalGoals", 0) > 0) == (sel != "no")
        if s not in JUGADOR or l is None or JUGADOR[s] not in j:
            return None
        v = j[JUGADOR[s]]
        return "nula" if v == l else (v > l) == (sel == "mas")
    try:
        t, _, q = s.partition("-")
        if t in ("1x2", "spreads", "oddeven") and q in CUENTA:
            a, b = r[CUENTA[q]]
            if t == "1x2":
                return sel == ("1" if a > b else "X" if a == b else "2")
            if t == "oddeven":
                return (sel == "ODD") == ((a + b if not eq else (a, b)[eq == "V"]) % 2 == 1)
            v = (a - b if sel == "1" else b - a) + l
            return "nula" if v == 0 else v > 0
        return M.acierto(tuple(k), r)
    except KeyError:
        return None   # ese dato no está


def pendientes(reg):
    return [x for m in reg.values() for x in m["sel"] if "ok" not in x and not x.get("sin")]


def pon(x, v):
    if v is not None:
        x["ok"] = bool(v)
        if v == "nula":
            x["nula"] = 1


def resuelve(reg, historico, ahora, avisos, api=None, maximo=0):
    """Primero ESPN (sale el mismo día), luego football-data.co.uk (tarda unos días) y, con lo que sobre del cupo, OddsPapi."""
    pend = [x for x in pendientes(reg) if dt.datetime.fromisoformat(x["hora"]) < ahora - dt.timedelta(hours=2, minutes=15)]
    if pend:
        busca = lambda x: (x["local"], x["visit"], x["hora"])
        dias = {(dt.datetime.fromisoformat(x["hora"]).astimezone(dt.timezone.utc) - dt.timedelta(hours=5)).strftime("%Y%m%d") for x in pend if not x["espn"]}
        tab = X.en_paralelo(lambda d: X.espn(f"soccer/all/scoreboard?dates={d}&limit=500")["events"], dias, avisos, "Resultados de ESPN")
        ev = {}
        for x in pend:
            if x["espn"] or busca(x) in ev:
                x["espn"] = x["espn"] or ev[busca(x)]; continue
            mejor = (0.75, None)
            for e in (e for v in tab.values() for e in v):
                if abs((dt.datetime.fromisoformat(e["date"].replace("Z", "+00:00")) - dt.datetime.fromisoformat(x["hora"])).total_seconds()) <= 5400:
                    c = {y["homeAway"]: y["team"]["displayName"] for y in e["competitions"][0]["competitors"]}
                    a, b = X.parecido(x["local"], c["home"]), X.parecido(x["visit"], c["away"])
                    if min(a, b) > 0.55 and (a + b) / 2 > mejor[0]:
                        mejor = ((a + b) / 2, e["id"])
            ev[busca(x)] = x["espn"] = mejor[1]
        res = X.en_paralelo(partido_espn, {x["espn"] for x in pend if x["espn"]}, avisos, "Partidos de ESPN")
        for x in pend:
            if x["espn"] in res:
                pon(x, sale(x["k"], res[x["espn"]]))
        fd = {(d, p["fecha"].isoformat(), p["local"], p["visit"]): p for d, ps in historico.items() for p in ps}
        for x in pend:
            r = fd.get((x["div"], x["dia"], x["local"], x["visit"]))
            if "ok" not in x and r and not x["k"][0].startswith("j:"):
                pon(x, sale(x["k"], r))
        if api and maximo:
            # lo que football-data.co.uk resolverá en unos días no se pregunta; del resto, primero lo que más apuestas desbloquea
            espera = lambda x: x["div"] and M.sabe(tuple(x["k"])) and dt.datetime.fromisoformat(x["hora"]) > ahora - dt.timedelta(days=4)
            api.resultados([x for x in pend if "ok" not in x and x.get("ids") and not espera(x)], maximo)
    for x in pendientes(reg):
        if dt.datetime.fromisoformat(x["hora"]) < ahora - dt.timedelta(days=ESPERA):
            x["sin"] = 1
    for m in reg.values():
        for b in m["ap"]:
            if b["e"] != "pendiente":
                continue
            xs = [m["sel"][i] for i in b["s"]]
            # si de una selección no hay datos, la apuesta no cuenta aunque otra haya fallado: contar solo los fallos falsearía el porcentaje
            if any("ok" not in x for x in xs):
                b["e"] = "sin datos" if all("ok" in x or x.get("sin") for x in xs) else "pendiente"
            elif all(x.get("nula") for x in xs):
                b["e"] = "nula"
            else:
                b["e"] = "acertada" if all(x["ok"] for x in xs) else "fallada"
                if any(x.get("nula") for x in xs):   # una selección anulada cuenta a cuota 1
                    b["c"] = round(math.prod(1 if x.get("nula") else o for x, o in zip(xs, b["o"])), 2)
                    b["p"] = round(math.prod(1 if x.get("nula") else x["p"] for x in xs), 4)


def cuenta(filas):
    """filas: (estado, probabilidad, cuota). Devuelve [acertadas, falladas, pendientes, nulas, sin datos, probabilidad media prevista, beneficio con 1 €]."""
    n = {e: sum(f[0] == e for f in filas) for e in ("acertada", "fallada", "pendiente", "nula", "sin datos")}
    ya = [f for f in filas if f[0] in ("acertada", "fallada")]
    return [*n.values(), round(sum(f[1] for f in ya) / len(ya), 4) if ya else None, round(sum(f[2] - 1 if f[0] == "acertada" else -1 for f in ya), 2)]


def estadisticas(reg, familia, grupo):
    """El resumen y los días cuentan solo `grupo`, lo que se recomienda ahora. Los grupos que ya no salen conservan su fila."""
    ap = [b for m in reg.values() for b in m["ap"]]; suyas = [b for b in ap if b["g"] == grupo]; sel = [x for m in reg.values() for x in m["sel"]]
    fa = lambda b: (b["e"], b["p"], b["c"])
    fs = lambda x: ("sin datos" if x.get("sin") else "pendiente" if "ok" not in x else "nula" if x.get("nula") else "acertada" if x["ok"] else "fallada", x["p"], x["o"])

    def por(xs, clave, f, orden=None):
        d = {}
        for x in xs:
            d.setdefault(clave(x), []).append(f(x))
        ks = sorted(d, key=orden or (lambda k: -len(d[k])))
        return [[k, *cuenta(d[k])] for k in ks]
    banda = lambda x: min(9, int(x["p"] * 10)) * 10
    return {"desde": min((b["dia"] for b in ap), default=None), "meses": sorted(reg), "apuestas": cuenta([fa(b) for b in suyas]), "selecciones": cuenta([fs(x) for x in sel]),
            "grupos": por(ap, lambda b: b["g"], fa, lambda k: (k != grupo, k == "Anteriores")),
            "mercados": por(sel, lambda x: familia(x["k"]), fs), "ligas": por(sel, lambda x: x["liga"], fs),
            "bandas": por(sel, banda, fs, lambda k: k), "dias": por(suyas, lambda b: b["dia"], fa, lambda k: k)}
