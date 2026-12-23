"""Genera las apuestas del día. Uso: python3 -I diario.py [auto|todo|recalcula]  ->  web/datos.json y web/historial.json
auto: mira el plan del día y no hace nada si no toca. todo: lee las cuotas. recalcula: usa las ya leídas, sin gastar cupo.
Con la variable ODDSPAPI_KEY usa bet365.es y winamax.es; sin ella, solo Bet365 de football-data.co.uk."""
import sys, os, json, math, itertools, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modelo as M, fuentes as F, contexto as X, plan as A

CUOTA_MIN_PATA, CUOTA_MIN, CUOTA_MAX, DIAS = 1.19, 2.0, 4.0, 7
MAX_PATAS, POR_NIVEL = 4, 10
NIVELES = (("Prudente", 2, 2.5), ("Equilibrada", 2.5, 3.2), ("Arriesgada", 3.2, 4.0001))
CASTIGO = 0.03   # cada selección de más suma error de estimación: tiene que compensarlo
WEB = os.path.join(F.AQUI, "web")
# Contra Bet365 el modelo no mejora al mercado en 1X2 y goles (ver validar.py): ahí manda el mercado.
PESO_MODELO = {"1x2": 0, "doble": 0, "ambos": 0, "goles": 0}
PESO_RESTO = 0.35
# Familias de mercados: sirven para que cada nivel tenga variedad. La web tiene la misma tabla (`FAM`).
FAMILIAS = {"goles": "goles puntos ambos correctscore exactscore oddeven firstgoal lastgoal highestscoringh highestscoringperiod toscore "
                     "toscoreinbh cleansheet bothscoreinallperiods scoreinallperiods scorelessquarter racetopoints firstscore",
            "handicap": "handicap handicap3", "corners": "corners firstcorner lastcorner racetocorners",
            "tarjetas": "tarjetas totals-red-cards bookings", "tiros": "tiros puerta paradas shotsongoal", "faltas": "faltas",
            "especiales": "penaltyawarded totals-own-goals totals-penalties-missed overtime safety twopointconversion firstdrivescore "
                          "totals-touchdowns totals-fieldgoals totals-sacks"}
FAMILIAS = {m: f for f, ms in FAMILIAS.items() for m in ms.split()}
RECOMIENDA = ("mercado", "mezcla", "aprox", "casa")


def familia(k):
    m = k[0].split("@")[0]
    if m.startswith("j:"):
        return "jugadores"
    return FAMILIAS.get(m) or FAMILIAS.get(m.split("-")[-1]) or "resultado"


def probabilidades(p, P):
    """Probabilidad final de cada selección, y de dónde sale."""
    ref = p["ref"]
    # la doble oportunidad sale del 1X2 sin margen
    for sel in ("1X", "12", "X2"):
        k = ("doble", "", sel, None)
        for casa in {c for s in "1X2" for c in ref.get(("1x2", "", s, None), {})}:
            xs = [ref.get(("1x2", "", s, None), {}).get(casa) for s in sel]
            if all(xs):
                ref.setdefault(k, {})[casa] = sum(xs)
    out = {}
    for k in {*P, *ref, *p["cuotas"]}:
        r = ref.get(k, {})
        pm = P.get(k)
        merc = r.get("pinnacle") or r.get("media") or (sum(r.values()) / len(r) if r else None)
        if merc and pm is not None:
            w = PESO_MODELO.get(k[0].split("@")[0], PESO_RESTO)
            out[k] = (w * pm + (1 - w) * merc, "mezcla" if w else "mercado")
            p.setdefault("solo_mercado", {})[k] = merc
        elif merc:
            out[k] = (merc, "mercado")
        elif pm is not None:
            out[k] = (pm, "modelo")
        elif len(p["cuotas"].get(k, {})) == 2:
            # solo un lado de la apuesta, pero en las dos casas: se les supone el margen habitual (un 7 % a cuota 1,87).
            # Pesa más la casa que lo ve menos probable: al elegir siempre la cuota alta, la media saldría optimista.
            baja, alta = sorted(o ** -1.11 for o in p["cuotas"][k].values())
            out[k] = (0.7 * baja + 0.3 * alta, "aprox")
        elif p["cuotas"].get(k):
            # una sola casa y un solo lado: es su cuota menos el margen habitual, así que nunca saldrá con valor
            out[k] = (next(iter(p["cuotas"][k].values())) ** -1.11, "casa")
        else:
            out[k] = (None, "")
    return out


def es_firme(p, k):
    """La probabilidad viene de una referencia fuerte (Pinnacle o la media de muchas casas)."""
    return bool({"pinnacle", "media"} & set(p["ref"].get(k, {})))


def boletos(partidos, hoy, ahora):
    """Al menos 10 opciones por nivel. Misma casa, un partido por selección, cuota total de 2 a 4.
    La web repite este mismo cálculo (función `genera`) cuando se filtra: si cambia aquí, cámbialo allí."""
    fin = dt.datetime.combine(hoy + dt.timedelta(days=1), dt.time(6), F.MADRID)   # la NBA de esta noche cuenta como hoy
    cand = []
    for casa in F.CASAS:
        patas = []
        for i, p in enumerate(partidos):
            if ahora < p["hora"] < fin:
                j = p.get("jug", {}); fuera = {*j.get("no", ()), *j.get("banca", ())}   # de baja, o suplente probable
                for k, (pr, org) in p["prob"].items():
                    if k[0].startswith("j:") and k[1] in fuera:
                        continue
                    o = p["cuotas"].get(k, {}).get(casa)
                    # sin referencia del mercado, o con un valor imposible, no se recomienda
                    if o and pr and org in RECOMIENDA and CUOTA_MIN_PATA <= o <= CUOTA_MAX \
                            and pr * o < (1.15 if es_firme(p, k) else 1.10):
                        patas.append((pr * o, pr, o, casa, i, k))
        patas.sort(key=lambda x: -x[0])
        mejores, porp, porf = [], {}, {}
        sitio = -(-40 // max(1, len({partidos[x[4]]["deporte"] for x in patas})))   # cada deporte tiene su hueco
        for x in patas:
            d = partidos[x[4]]["deporte"]
            f, m = familia(x[5]), (x[4], *x[5][:2])   # m: el mismo mercado con otra línea
            if porf.get(m, 0) < 2 and porp.get(x[4], 0) < 9 and porf.get((d, f), 0) < 6 and porf.get(d, 0) < sitio and porf.get((f, x[4]), 0) < 3 and len(mejores) < 40:
                porp[x[4]] = porp.get(x[4], 0) + 1; porf[d, f] = porf.get((d, f), 0) + 1; porf[d] = porf.get(d, 0) + 1
                porf[m] = porf.get(m, 0) + 1
                porf[f, x[4]] = porf.get((f, x[4]), 0) + 1; mejores.append(x)
        for n in range(1, MAX_PATAS + 1):
            for c in itertools.combinations(mejores, n):
                o = math.prod(x[2] for x in c)
                if CUOTA_MIN <= o <= CUOTA_MAX and len({x[4] for x in c}) == n:
                    pr = math.prod(x[1] for x in c)
                    cand.append((pr * o - CASTIGO * (n - 1), pr, o, c))
    cand.sort(key=lambda x: -x[0])
    out = []
    for nombre, lo, hi in NIVELES:
        nivel = [x for x in cand if lo <= x[2] < hi]
        elegidas, usos = [], {}
        # primero, tres de fútbol y dos de cada otro deporte que se juegue hoy (sin repetir selección); luego, las mejores
        deps = lambda x: {partidos[y[4]]["deporte"] for y in x[3]}
        for d in sorted({e for x in nivel for e in deps(x)}):
            for _ in range(3 if d == "futbol" else 2):
                x = next((x for x in nivel if deps(x) == {d} and all((y[4], *y[5][:2]) not in usos for y in x[3])), None)
                if x:
                    elegidas.append(x)
                    for i in (*[(y[4], *y[5][:2]) for y in x[3]], *{familia(y[5]) for y in x[3]}):
                        usos[i] = usos.get(i, 0) + 1
        # variedad: ni una selección ni una familia de mercados se repite más de lo imprescindible para llegar a 10
        for tope, tfam in ((1, 2), (1, 3), (2, 4), (3, 6), (5, 10), (99, 99)):
            for x in nivel:
                ids = [(y[4], *y[5][:2]) for y in x[3]]; fs = {familia(y[5]) for y in x[3]}
                if len(elegidas) < POR_NIVEL and x not in elegidas and all(usos.get(i, 0) < tope for i in ids) \
                        and all(usos.get(f, 0) < tfam for f in fs):
                    elegidas.append(x)
                    for i in (*ids, *fs):
                        usos[i] = usos.get(i, 0) + 1
            if len(elegidas) >= POR_NIVEL:
                break
        for _, pr, o, c in sorted(elegidas, key=lambda x: -x[0]):
            # valor según el mercado solo; si depende de las estadísticas o de una sola casa, está sin demostrar
            evm = math.prod(partidos[x[4]].get("solo_mercado", {}).get(x[5], x[1]) * x[2] for x in c) - 1
            firme = evm > 0 and all(es_firme(partidos[x[4]], x[5]) for x in c)
            ev = pr * o
            out.append({"nombre": nombre, "casa": c[0][3], "cuota": round(o, 2), "prob": round(pr, 4),
                        "valor": round(ev - 1, 4), "firme": firme,
                        "stake": round(min(2 if firme else 0.5, 25 * max(0, (ev - 1) / (o - 1))), 2),
                        "patas": [{"partido": x[4], "k": list(x[5]), "cuota": x[2], "prob": round(x[1], 4)} for x in c]})
    return out


def liquida(hist, historico):
    """Marca como acertadas o falladas las apuestas de días anteriores con los resultados oficiales."""
    res = {(d, p["fecha"].isoformat(), p["local"], p["visit"]): p for d, ps in historico.items() for p in ps}
    for b in hist:
        if b["estado"] != "pendiente":
            continue
        for x in b["patas"]:
            r = res.get((x["div"], x["dia"], x["local"], x["visit"]))
            if "ok" not in x and r and not x["k"][0].startswith("j:"):
                v = M.acierto(tuple(x["k"]), r)
                if v is not None:
                    x["ok"] = bool(v)
                    if v == "nula":
                        x["nula"] = True
        ok = [x.get("ok") for x in b["patas"]]
        if any(x.get("nula") for x in b["patas"]):   # una selección anulada cuenta a cuota 1
            b["cuota"] = round(math.prod(1 if x.get("nula") else x["cuota"] for x in b["patas"]), 2)
        b["estado"] = "fallada" if False in ok else "acertada" if all(ok) else "pendiente"


def escribe(nombre, d):
    os.makedirs(WEB, exist_ok=True)
    ruta = os.path.join(WEB, nombre)
    with open(ruta + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(ruta + ".tmp", ruta)


def main(modo="todo"):
    ahora = dt.datetime.now(F.MADRID); hoy = ahora.date(); avisos = []
    estado, fest = {}, os.path.join(F.CACHE, "plan.json")
    if os.path.exists(fest):
        with open(fest, encoding="utf-8") as f:
            estado = json.load(f)
    tarea = {"todo": "todo", "recalcula": []}.get(modo, A.toca(estado, ahora))
    if modo == "auto" and not tarea:
        print("No toca actualizar"); return False
    leer = "todo" if tarea == "todo" else {x["gid"] for x in tarea if x["gid"]}
    for x in tarea if tarea != "todo" else []:
        x["hecha"] = True
    historico = F.historico(hoy, avisos)
    partidos, casas = [], set()
    clave = os.environ.get("ODDSPAPI_KEY", "").strip()
    ruta = os.path.join(WEB, "historial.json")
    hist = []
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            hist = json.load(f)
    if clave:
        try:
            eq = {d: {t for p in ps if (hoy - p["fecha"]).days < 200 for t in (p["local"], p["visit"])}
                  for d, ps in historico.items()}
            api = F.OddsPapi(clave, hoy, avisos)
            if leer == "todo":
                api.resultados(hist)
            partidos, casas = api.partidos(eq, leer)
            leido = {g: dt.datetime.fromisoformat(t) for g, t in api.leido.items()}
            if api.todo or not estado:
                estado = {"dia": hoy.isoformat(), "plan": A.planifica(partidos, api.coste, leido, ahora, A.presupuesto(api.quedan - api.hechas, partidos, ahora))}
            # lo que ha fallado se intenta una vez más al cabo de una hora
            if leer and api.fallos and not estado.get("repetida") and api.quedan > api.hechas:
                estado["repetida"] = True
                estado["plan"] += [{"hora": (ahora + dt.timedelta(hours=1)).isoformat(timespec="minutes"), "gid": g, "por": "", "n": 0} for g in sorted(api.fallos)]
            print("Consultas:", api.hechas, "de", api.quedan, "que quedaban")
        except (RuntimeError, KeyError, TypeError, ValueError) as e:
            avisos.append(f"OddsPapi: {type(e).__name__} {e}".replace(clave, "***"))
    if clave and estado.get("dia") != hoy.isoformat() and leer == "todo":   # si OddsPapi no responde, no se insiste cada media hora
        estado = {"dia": hoy.isoformat(), "plan": [{"hora": (ahora + dt.timedelta(hours=2)).isoformat(timespec="minutes"), "gid": g, "por": "", "n": 0}
                                                   for g in ({x["gid"] for x in estado.get("plan", []) if x["gid"]} or {None})]}
    with open(fest, "w", encoding="utf-8") as f:
        json.dump(estado, f, ensure_ascii=False)
    fuente = "es" if casas & set(F.CASAS) else "fd"
    vistos = {(p["div"], p["local"], p["visit"]): p for p in partidos}
    for nombre, f in (("Próximos partidos", F.proximos), ("Calendario", F.calendario)):
        try:
            nuevos = f()
        except (RuntimeError, KeyError, ValueError) as e:
            avisos.append(f"{nombre}: {e}"); continue
        for p in nuevos:
            k = (p["div"], p["local"], p["visit"])
            q = vistos.get(k)
            if not q:
                vistos[k] = p; partidos.append(p)
            elif q is not p:   # la media del mercado sirve de referencia; las cuotas .es no se tocan
                for kk, r in p["ref"].items():
                    if "media" in r:
                        q["ref"].setdefault(kk, {})["media"] = r["media"]
    partidos = [p for p in partidos if ahora < p["hora"] < ahora + dt.timedelta(days=DIAS)]
    partidos.sort(key=lambda p: (p["hora"], list(F.LIGAS).index(p["div"]) if p["div"] else 99))
    try:
        ctx = X.reune(partidos, historico, hoy, avisos)
        for p in partidos:
            p["jug"] = X.jugadores(p, ctx["partidos"].get(X.clave(p), {}))
        escribe("contexto.json", ctx)
    except Exception as e:   # son datos de apoyo: si fallan, las apuestas salen igual
        avisos.append(f"Contexto: {type(e).__name__} {e}")
    mods = {}
    for p in partidos:
        P, p["med"] = {}, None
        d = p["div"]
        if d:
            mod = mods.get(d) or mods.setdefault(d, M.Modelo(historico[d], hoy))
            if min(mod.n[p["local"]], mod.n[p["visit"]]) >= 5:
                P, p["med"] = M.mercados(mod, p["local"], p["visit"], p["cuotas"], p.get("arb"))
        p["prob"] = probabilidades(p, P)
    bs = boletos(partidos, hoy, ahora)
    escribe("datos.json", {"v": 3,
        "generado": ahora.isoformat(timespec="minutes"), "dia": hoy.isoformat(), "fuente": fuente, "avisos": avisos,
        "plan": [{k: x[k] for k in ("hora", "por", "n")} for x in estado.get("plan", []) if not x.get("hecha")],
        "boletos": bs,
        "partidos": [{"liga": p["liga"], "div": p["div"], "deporte": p["deporte"], "hora": p["hora"].isoformat(timespec="minutes"),
                      "local": p["local"], "visit": p["visit"], "jug": p.get("jug") or {}, "leido": p.get("leido"), "menor": int(bool(p.get("menor"))),
                      "med": {s: [round(x, 2) for x in v] for s, v in p["med"].items()} if p["med"] else None,
                      "m": [[*k, round(pr, 4) if pr else None, org, p["cuotas"].get(k, {}).get("bet365"),
                             p["cuotas"].get(k, {}).get("winamax"), int(es_firme(p, k) and org != "mezcla")]
                            for k, (pr, org) in sorted(p["prob"].items(), key=lambda x: str(x[0]))
                            # fuera las líneas extremas, que nadie juega
                            if (0.05 < (pr or 0) < 0.95 if not p["cuotas"].get(k) else 1.1 <= max(p["cuotas"][k].values()) <= (6 if k[3] is not None else 26))
                            # jugadores: solo a cuatro días vista y con cuotas que sirven para una combinada
                            and (not k[0].startswith("j:") or p["hora"] < ahora + dt.timedelta(days=4)
                                 and any(1.15 <= o <= 6 for o in p["cuotas"].get(k, {}).values()))]}
                     for p in partidos]})
    if not any(b["dia"] == hoy.isoformat() and b["fuente"] == fuente for b in hist):   # lo publicado por la mañana no se reescribe
        # al historial va la primera de cada nivel: es la que la app recomienda
        for b in [next(b for b in bs if b["nombre"] == n) for n in dict.fromkeys(b["nombre"] for b in bs)]:
            hist.append({"dia": hoy.isoformat(), "estado": "pendiente", "fuente": fuente,
                         **{k: b[k] for k in ("nombre", "casa", "cuota", "prob", "valor", "firme")},
                         "patas": [{**x, "div": partidos[x["partido"]]["div"], "dia": partidos[x["partido"]]["hora"].date().isoformat(),
                                    "hora": partidos[x["partido"]]["hora"].isoformat(), "id": partidos[x["partido"]].get("id"),
                                    "ids": partidos[x["partido"]].get("ids", {}).get(tuple(x["k"])), "deporte": partidos[x["partido"]]["deporte"], "local": partidos[x["partido"]]["local"], "visit": partidos[x["partido"]]["visit"]} for x in b["patas"]]})
    liquida(hist, historico)
    escribe("historial.json", hist)
    print(len(partidos), "partidos,", len(bs), "apuestas, fuente", fuente); print("\n".join(avisos))
    return True


if __name__ == "__main__":
    hecho = main(*sys.argv[1:2])
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"hecho={int(hecho)}\n")
