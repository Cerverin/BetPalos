"""Genera las apuestas del día. Uso: python3 -I diario.py [auto|todo|recalcula]  ->  web/datos.json, web/registro-*.json y web/aciertos.json
auto: mira el plan del día y no hace nada si no toca. todo: lee las cuotas. recalcula: usa las ya leídas, sin gastar cupo.
Con la variable ODDSPAPI_KEY usa bet365.es; sin ella, solo Bet365 de football-data.co.uk."""
import sys, os, json, math, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modelo as M, fuentes as F, contexto as X, plan as A, registro as R

CUOTA_MAX, DIAS, POR_GRUPO = 4.0, 7, 30
# Cómo se buscan las apuestas: cuota y probabilidad mínimas de cada selección, cuántas se juntan, cuota y probabilidad mínimas del total,
# y cuántas selecciones se prueban por debajo y por encima de una cuota (para que haya de las dos)
BUSCA = {"segura": (1.10, 0.7, 1, 3, 1.19, 0.7, 1.25, (20, 20)),
         "muchas": (1.19, 0.7, 3, 4, 2, 0, 1.4, (28, 8)),
         "valor": (1.19, 0, 1, 8, 2, 0, 1.4, (12, 18))}
# nombre, búsqueda, cuota mínima y máxima, y máximo de selecciones
GRUPOS = (("70 % o más", "segura", 1.19, 2, 3), ("Cuota 2", "valor", 2, 2.5, 4), ("Cuotas pequeñas", "muchas", 2, 4.0001, 4),
          ("Cuota más alta", "valor", 2.5, 4.0001, 8))
CASTIGO = 0.03   # cada selección de más suma error de estimación: tiene que compensarlo
WEB = os.path.join(F.AQUI, "web")
# Contra Bet365 el modelo no mejora al mercado en 1X2 y goles (ver validar.py): ahí manda el mercado.
PESO_MODELO = {"1x2": 0, "doble": 0, "ambos": 0, "goles": 0}
PESO_RESTO = 0.35
# Familias de mercados: sirven para que cada nivel tenga variedad. La web tiene la misma tabla (`FAM`).
FAMILIAS = {"goles": "goles ambos correctscore exactscore oddeven firstgoal lastgoal highestscoringh toscore "
                     "toscoreinbh cleansheet",
            "handicap": "handicap handicap3", "corners": "corners firstcorner lastcorner racetocorners",
            "tarjetas": "tarjetas totals-red-cards bookings", "tiros": "tiros puerta paradas shotsongoal", "faltas": "faltas",
            "especiales": "penaltyawarded totals-own-goals totals-penalties-missed"}
FAMILIAS = {m: f for f, ms in FAMILIAS.items() for m in ms.split()}
RECOMIENDA = ("mercado", "mezcla", "casa")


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
        elif p["cuotas"].get(k):
            # un solo lado de la apuesta: es su cuota menos el margen habitual (un 7 % a cuota 1,87), así que nunca saldrá con valor
            out[k] = (next(iter(p["cuotas"][k].values())) ** -1.11, "casa")
        else:
            out[k] = (None, "")
    return out


def es_firme(p, k):
    """La probabilidad viene de una referencia fuerte (Pinnacle o la media de muchas casas)."""
    return bool({"pinnacle", "media"} & set(p["ref"].get(k, {})))


def boletos(partidos, hoy, ahora):
    """Hasta 30 apuestas por grupo, de más a menos probable. Un partido por selección. Si no hay 30 que cumplan, salen menos.
    La web repite este mismo cálculo (función `genera`) cuando se filtra: si cambia aquí, cámbialo allí."""
    fin = dt.datetime.combine(hoy + dt.timedelta(days=1), dt.time(6), F.MADRID)   # lo de esta madrugada cuenta como hoy
    cand = {b: [] for b in BUSCA}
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
                    if o and pr and org in RECOMIENDA and 1.10 <= o <= CUOTA_MAX \
                            and pr * o < (1.15 if es_firme(p, k) else 1.10):
                        patas.append((pr * o, pr, o, casa, i, k))
        patas.sort(key=lambda x: -x[0])
        for b, (omin, pmin, nmin, nmax, total, ptotal, corte, cabe) in BUSCA.items():
            mejores, usos = [], {}
            for x in patas:
                f, m = familia(x[5]), (x[4], *x[5][:2])   # m: el mismo mercado con otra línea
                if x[2] < omin or x[1] < pmin:
                    continue
                t = x[2] < corte
                topes = {m: 2, (t, x[4]): 9, (t, f): 6, (t, f, x[4]): 3, t: cabe[0 if t else 1]}
                if all(usos.get(k, 0) < n for k, n in topes.items()):
                    mejores.append(x)
                    for k in topes:
                        usos[k] = usos.get(k, 0) + 1

            def junta(desde, c, o, pr):
                n = len(c)
                if n >= nmin and o >= total:
                    # las de cuotas pequeñas se eligen por probabilidad de acertarlas todas; el resto, por valor
                    cand[b].append((pr if b == "muchas" else pr * o - CASTIGO * (n - 1), pr, o, c))
                if n < nmax:
                    for q in range(desde, len(mejores)):
                        x = mejores[q]
                        if o * x[2] <= CUOTA_MAX and pr * x[1] >= ptotal and all(x[4] != y[4] for y in c):
                            junta(q + 1, (*c, x), o * x[2], pr * x[1])
            junta(0, (), 1, 1)
    for x in cand.values():
        x.sort(key=lambda x: -x[0])
    out, vistas = [], set()   # vistas: para no repetir la misma apuesta en dos grupos
    for nombre, b, lo, hi, nmax in GRUPOS:
        grupo = [x for x in cand[b] if lo <= x[2] < hi and len(x[3]) <= nmax]
        elegidas, ya, usos = [], set(), {}
        # variedad: ni una selección, ni una familia de mercados, ni un número de selecciones se repite más de lo imprescindible para llegar a 30.
        # La primera vuelta guarda sitio para las dos mejores de cada número de selecciones
        for tope, tfam, tnum in ((3, 99, 2), (1, 2, 6), (1, 3, 8), (2, 4, 10), (2, 8, 12), (3, 12, 15), (5, 20, 20), (99, 99, 99)):
            for q, x in enumerate(grupo):
                if len(elegidas) >= POR_GRUPO:
                    break
                ids = [(y[4], *y[5][:2]) for y in x[3]]; fs = {familia(y[5]) for y in x[3]}; n = len(x[3])
                if q not in ya and x[3] not in vistas and (usos.get(n, 0) < tnum or b == "segura" and tnum > 2) and all(usos.get(i, 0) < tope for i in ids) and all(usos.get(f, 0) < tfam for f in fs):
                    elegidas.append(x); ya.add(q); vistas.add(x[3])
                    for i in (*ids, *fs, n):
                        usos[i] = usos.get(i, 0) + 1
            if len(elegidas) >= POR_GRUPO:
                break
        for _, pr, o, c in sorted(elegidas, key=lambda x: (-x[1], -x[0])):   # se enseñan de más a menos probable
            # valor según el mercado solo; si depende de las estadísticas o de una sola casa, está sin demostrar
            evm = math.prod(partidos[x[4]].get("solo_mercado", {}).get(x[5], x[1]) * x[2] for x in c) - 1
            firme = evm > 0 and all(es_firme(partidos[x[4]], x[5]) for x in c)
            ev = pr * o
            out.append({"nombre": nombre, "casa": c[0][3], "cuota": round(o, 2), "prob": round(pr, 4),
                        "valor": round(ev - 1, 4), "firme": firme,
                        "stake": round(min(2 if firme else 0.5, 25 * max(0, (ev - 1) / (o - 1))), 2),
                        "patas": [{"partido": x[4], "k": list(x[5]), "cuota": x[2], "prob": round(x[1], 4)} for x in c]})
    return out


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
    reg, api, sobra = R.carga(WEB), None, 0
    if clave:
        try:
            eq = {d: {t for p in ps if (hoy - p["fecha"]).days < 200 for t in (p["local"], p["visit"])}
                  for d, ps in historico.items()}
            api = F.OddsPapi(clave, hoy, avisos)
            if leer == "todo":   # hasta una cuarta parte de lo que toca hoy va a comprobar resultados que no están en otro sitio
                sobra = max(2, int(A.parte_de_hoy(api.quedan, ahora) / 4))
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
        "partidos": [{"liga": p["liga"], "div": p["div"], "hora": p["hora"].isoformat(timespec="minutes"),
                      "local": p["local"], "visit": p["visit"], "jug": p.get("jug") or {}, "leido": p.get("leido"), "menor": int(bool(p.get("menor"))), "imp": p.get("imp", 1),
                      "med": {s: [round(x, 2) for x in v] for s, v in p["med"].items()} if p["med"] else None,
                      "m": [[*k, round(pr, 4) if pr else None, org, p["cuotas"].get(k, {}).get("bet365"),
                             int(es_firme(p, k) and org != "mezcla")]
                            for k, (pr, org) in sorted(p["prob"].items(), key=lambda x: str(x[0]))
                            # fuera las líneas extremas, que nadie juega
                            if (0.05 < (pr or 0) < 0.95 if not p["cuotas"].get(k) else 1.1 <= max(p["cuotas"][k].values()) <= (6 if k[3] is not None else 26))
                            # jugadores: solo a cuatro días vista y con cuotas que sirven para una combinada
                            and (not k[0].startswith("j:") or p["hora"] < ahora + dt.timedelta(days=4)
                                 and any(1.15 <= o <= 6 for o in p["cuotas"].get(k, {}).values()))]}
                     for p in partidos]})
    R.anota(reg, bs, partidos, ahora)
    R.resuelve(reg, historico, ahora, avisos, api, sobra)
    for mes, m in reg.items():
        escribe(f"registro-{mes}.json", m)
    escribe("aciertos.json", R.estadisticas(reg, familia, [g[0] for g in GRUPOS]))
    print(len(partidos), "partidos,", len(bs), "apuestas, fuente", fuente); print("\n".join(avisos))
    return True


if __name__ == "__main__":
    hecho = main(*sys.argv[1:2])
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f"hecho={int(hecho)}\n")
