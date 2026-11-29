#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
comparar_khipu.py  (v3)
=======================
Compara el khipu modelo de HUÁNUCO (26 cuerdas, CSV) contra un corpus de khipus
(MySQL o SQLite) y muestra los más parecidos, dando MÁXIMO PESO a la similitud
de los ESPACIADOS entre grupos.

Estructura del modelo (10 grupos comparados, en orden):
  REGISTROS ESTATALES (cuerdas 1-6, tres grupos de 2)
     1 construcción (1-2) | 2 inca y su hijo (3-4) | 3 territorios (5-6)
  REGISTROS LOCALES (cuerdas 7-21, seis categorías)
     4 extractores (4) | 5 tejedores (2) | 6 pastores (1)
     7 productores (4) | 8 cazadores (1) | 9 artesanos (3)
  OTROS (cuerdas 22-24, clasificación «otros»): se clasifica dentro de LOCAL y
   puntúa junto con los demás grupos locales
  CUERDAS 25 (estatal) y 26 (local) del modelo, valor 500 cada una: figuran en el
   modelo, pero solo se comparan si el khipu del corpus procede de la SIERRA del Perú
   (se contrastan con las dos últimas cuerdas principales del khipu: valor relativo
   al promedio del khipu + color). Si no es de la sierra o no tiene procedencia, se omiten.

Espaciado = distancia (cm) desde un grupo hasta el siguiente (columna
group_spacing_cm). Se compara en proporción al promedio de cada khipu, así
no depende de la escala. El último grupo de un khipu no tiene "siguiente":
se trata como sin dato.

Uso:
  python comparar_khipu.py --db quipus.sqlite quipus__1_.sqlite quipus__2_.sqlite \
         --modelo modelo_huanuco.csv --modelo-sqlite quipus__3_.sqlite
  python comparar_khipu.py --db mysql://usuario:clave@localhost:3306/quipus --modelo modelo_huanuco.csv
  python comparar_khipu.py --db quipus.sqlite --quipu QU0036      # detalle de uno
  # procedencia en otra tabla/archivo (CSV o SQLite):
  python comparar_khipu.py --db quipus.sqlite --modelo modelo_huanuco.csv \
         --procedencia procedencia.csv --proc-id quipu_id --proc-col provenance
  # si ya existe una columna 0/1 de sierra:  --sierra-col es_sierra
"""
import argparse, csv, math, os, re, sqlite3, sys, unicodedata
from collections import defaultdict
from itertools import zip_longest

# ---------------------------------------------------------------- CONFIGURACIÓN
# grupo -> (servicio, nombre, entra_al_puntaje)
SEGMENTACION = {
    1:  ("estatal",      "construcción",            True),
    2:  ("estatal",      "inca y su hijo",          True),
    3:  ("estatal",      "territorios",             True),
    4:  ("local",        "1 extractores",           True),
    5:  ("local",        "2 tejedores",             True),
    6:  ("local",        "3 pastores",              True),
    7:  ("local",        "4 productores",           True),
    8:  ("local",        "5 cazadores",             True),
    9:  ("local",        "6 artesanos",             True),
    10: ("local",         "otros (cuerdas 22-24)", True),
}
# grupo -> (cuerda inicial, cuerda final) por recorded_order en el modelo
LIMITES_MODELO = {1: (1, 2), 2: (3, 4), 3: (5, 6), 4: (7, 10), 5: (11, 12), 6: (13, 13),
                  7: (14, 17), 8: (18, 18), 9: (19, 21), 10: (22, 24)}
ETIQUETA = {1: "c", 2: "i", 3: "t", 4: "1", 5: "2", 6: "3", 7: "4", 8: "5", 9: "6",
            10: "o"}
LEYENDA = ("c construcción, i inca e hijo, t territorios | 1 extractores, 2 tejedores, 3 pastores, "
           "4 productores, 5 cazadores, 6 artesanos | o otros (22-24, dentro de local)")

# Cuerdas 25 y 26 del modelo: solo puntúan si el khipu del corpus es de la sierra.
EXTRA = {25: ("estatal", "cuerda 25 (estatal)"), 26: ("local", "cuerda 26 (local)")}
VALOR_EXTRA = 500
PESO_EXTRA_VALOR, PESO_EXTRA_COLOR = 0.7, 0.3
# Términos que indican SIERRA (se buscan dentro del texto de procedencia, sin tildes ni mayúsculas).
# Solo departamentos predominantemente serranos y sitios claramente serranos. Los casos mixtos
# (Áncash, La Libertad, Arequipa, Lima provincias, Moquegua, Tacna...) NO están: añádelos con
# --sierra-extra si los consideras sierra.
SIERRA_TERMINOS = ["cajamarca", "huanuco", "pasco", "junin", "huancavelica", "ayacucho",
                   "apurimac", "cusco", "cuzco", "puno", "sierra", "highland", "mantaro",
                   "jauja", "huamachuco", "huaraz", "vilcashuaman", "urubamba", "machu picchu",
                   "ollantaytambo", "sacsayhuaman"]
COLS_PROC_AUTO = ("provenance", "procedencia", "origin", "provenience")

ID_MODELO = "QU1001"
# El espaciado manda. Pesos de cada criterio (se renormalizan si falta alguno).
PESOS = {"espaciado": 0.60, "cuerdas": 0.20, "color": 0.10, "igualdad": 0.05, "subsidiarias": 0.05}
PENALIDAD_HUECO = 0.25

COLUMNAS_CSV = ["cord_id", "quipu_id", "record_index", "recorded_order", "total_value",
                "color_pattern", "value_status", "color_status", "okr_level", "parent_cord_id",
                "okr_classification", "okr_group_id", "group_spacing_cm",
                "grupo_modelo", "servicio", "categoria"]


# ---------------------------------------------------------------- CONEXIÓN / LECTURA
def conectar(destino):
    if destino.startswith("mysql://"):
        try:
            import pymysql
        except ImportError:
            sys.exit("Falta pymysql:  pip install pymysql")
        m = re.match(r"mysql://([^:@]+)(?::([^@]*))?@([^:/]+)(?::(\d+))?/(.+)", destino)
        if not m:
            sys.exit("URL inválida. Formato: mysql://usuario:clave@host:3306/base")
        user, pwd, host, port, base = m.groups()
        con = pymysql.connect(host=host, port=int(port or 3306), user=user, password=pwd or "",
                              database=base, charset="utf8mb4",
                              cursorclass=pymysql.cursors.DictCursor)
        return con, f"mysql:{base}"
    con = sqlite3.connect(destino)
    con.row_factory = sqlite3.Row
    return con, os.path.basename(destino)


def leer_cuerdas(con, tabla="cord"):
    cur = con.cursor()
    cur.execute(f"SELECT * FROM {tabla}")
    return [dict(r) for r in cur.fetchall()]


def normalizar(r):
    out = {}
    for k, v in r.items():
        if v is None or v == "" or v.lower() in ("none", "null", "nan"):
            out[k] = None
        elif k in ("recorded_order", "total_value", "okr_level", "okr_group_id", "record_index"):
            out[k] = int(float(v))
        elif k == "group_spacing_cm":
            out[k] = float(v)
        else:
            out[k] = v
    return out


def leer_modelo_csv(ruta):
    with open(ruta, newline="", encoding="utf-8") as f:
        return [normalizar(r) for r in csv.DictReader(f)]


def grupo_del_modelo(orden):
    for g, (a, b) in LIMITES_MODELO.items():
        if a <= (orden or 0) <= b:
            return g
    return None


def exportar_modelo_csv(sqlite_modelo, ruta_csv):
    con = sqlite3.connect(sqlite_modelo)
    con.row_factory = sqlite3.Row
    filas = [dict(r) for r in con.execute("SELECT * FROM cord WHERE quipu_id=? ORDER BY rowid", (ID_MODELO,))]
    for r in filas:
        g = grupo_del_modelo(r["recorded_order"]) if r["okr_level"] == 1 else None
        r["grupo_modelo"] = g
        r["servicio"], r["categoria"] = (SEGMENTACION[g][0], SEGMENTACION[g][1]) if g else (None, None)
        if g is None and r["okr_level"] == 1:
            if r["recorded_order"] in EXTRA:
                r["servicio"] = EXTRA[r["recorded_order"]][0]
                r["categoria"] = EXTRA[r["recorded_order"]][1] + " [solo sierra]"
            else:
                r["servicio"], r["categoria"] = "omitida", "fuera de la comparación"
    with open(ruta_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS_CSV, extrasaction="ignore")
        w.writeheader()
        w.writerows(filas)


# ---------------------------------------------------------------- SEGMENTACIÓN
def firma_igualdad(valores):
    vistos, firma = {}, []
    for v in valores:
        firma.append(vistos.setdefault(v, len(vistos)))
    return tuple(firma)


def tokens_color(p):
    return set(t for t in re.split(r"[:\-/ ,+]+", p or "") if t)


def construir_grupos(filas, es_modelo=False):
    """Grupos de cuerdas principales (nivel 1) de un khipu, en orden de posición."""
    principales = [r for r in filas if r.get("okr_level") in (None, 1)]
    por_grupo = defaultdict(list)
    for r in principales:
        clave = grupo_del_modelo(r.get("recorded_order")) if es_modelo else r.get("okr_group_id")
        if es_modelo and clave is None:
            continue          # cuerdas omitidas del modelo (25 y 26)
        por_grupo[clave].append(r)
    ids = {g: {c["cord_id"] for c in cs} for g, cs in por_grupo.items()}
    subs = defaultdict(int)
    for r in filas:
        if r.get("parent_cord_id") and (r.get("okr_level") or 0) > 1:
            for g, s in ids.items():
                if r["parent_cord_id"] in s:
                    subs[g] += 1
    tiene_subs = "parent_cord_id" in filas[0]
    grupos = []
    for g in sorted(por_grupo, key=lambda x: (x is None, x)):
        cs = sorted(por_grupo[g], key=lambda c: (c.get("recorded_order") or 0))
        esp = [c["group_spacing_cm"] for c in cs if c.get("group_spacing_cm") is not None]
        col = set()
        for c in cs:
            col |= tokens_color(c.get("color_pattern"))
        vals = [c.get("total_value") for c in cs]
        grupos.append({"id": g, "n": len(cs), "espaciado": esp[-1] if esp else None,
                       "colores": col, "vals": vals, "igualdad": firma_igualdad(vals),
                       "subs": subs[g] if tiene_subs else None})
    if grupos and not es_modelo:
        grupos[-1]["espaciado"] = None      # el último grupo no tiene "siguiente"
    ref = [g["espaciado"] for g in grupos if g["espaciado"]]
    ref = sum(ref) / len(ref) if ref else 1.0
    for g in grupos:
        g["rel"] = None if g["espaciado"] is None else g["espaciado"] / ref
    return grupos


# ---------------------------------------------------------------- PROCEDENCIA
def sin_tildes(t):
    t = unicodedata.normalize("NFD", str(t or ""))
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower()


def es_sierra(texto, extra=()):
    t = sin_tildes(texto)
    return any(sin_tildes(x) in t for x in list(SIERRA_TERMINOS) + list(extra) if x)


def cargar_procedencia(rutas, tabla, col_id, col_proc, col_sierra):
    """quipu_id -> {'texto': str, 'sierra': True/False/None}. CSV o SQLite."""
    out = {}
    for ruta in rutas or []:
        if ruta.lower().endswith(".csv"):
            with open(ruta, newline="", encoding="utf-8") as f:
                filas = list(csv.DictReader(f))
        else:
            con = sqlite3.connect(ruta)
            con.row_factory = sqlite3.Row
            filas = [dict(r) for r in con.execute(f"SELECT * FROM {tabla}")]
            con.close()
        for r in filas:
            qid = str(r.get(col_id) or "").strip()
            if not qid:
                continue
            marca = None
            if col_sierra and r.get(col_sierra) not in (None, ""):
                marca = str(r[col_sierra]).strip().lower() in ("1", "true", "si", "sí", "yes", "x")
            texto = (r.get(col_proc) or "") if col_proc else ""
            if qid not in out or texto:
                out[qid] = {"texto": str(texto), "sierra": marca}
    return out


def procedencia_de(qid, filas, tabla_proc):
    """Devuelve (texto, marca_explícita) desde la tabla externa o desde columnas de cord."""
    if qid in tabla_proc:
        return tabla_proc[qid]["texto"], tabla_proc[qid]["sierra"]
    for r in filas:
        for c in COLS_PROC_AUTO:
            if r.get(c):
                return str(r[c]), None
    return "", None


# ---------------------------------------------------------------- CUERDAS 25 y 26
def principales_ordenadas(filas):
    p = [r for r in filas if r.get("okr_level") in (None, 1)]
    return sorted(p, key=lambda c: (c.get("recorded_order") or 0))


def promedio_valores(cuerdas):
    v = [c["total_value"] for c in cuerdas if c.get("total_value") is not None]
    return sum(v) / len(v) if v else None


def extras_modelo(filas_modelo, gm, valor):
    """Cuerdas 25 y 26 del modelo: valor relativo al promedio de las 24 cuerdas comparadas."""
    vals = [v for g in gm for v in g["vals"] if v is not None]
    media = sum(vals) / len(vals) if vals else None
    out = {}
    for orden in EXTRA:
        fila = next((r for r in filas_modelo if r.get("okr_level") in (None, 1)
                     and r.get("recorded_order") == orden), None)
        out[orden] = {"valor": valor,
                      "rel": valor / media if media else None,
                      "colores": tokens_color(fila.get("color_pattern")) if fila else set()}
    return out


def extras_khipu(filas):
    """Penúltima y última cuerda principal del khipu <-> cuerdas 25 y 26 del modelo."""
    p = principales_ordenadas(filas)
    media = promedio_valores(p)
    out = {}
    for orden, c in zip((25, 26), (p[-2:] if len(p) >= 2 else [None, None])):
        if c is None:
            out[orden] = None
            continue
        v = c.get("total_value")
        out[orden] = {"valor": v, "rel": (v / media) if (v is not None and media) else None,
                      "colores": tokens_color(c.get("color_pattern"))}
    return out


def sim_extra(q, m):
    if q is None:
        return {"valor": 0.0, "color": 0.0, "total": 0.0}
    a, b = q["rel"], m["rel"]
    sv = 0.5 if (a is None or b is None) else (1 - abs(a - b) / max(a, b, 1e-9))
    u = q["colores"] | m["colores"]
    sc = len(q["colores"] & m["colores"]) / len(u) if u else 1.0
    return {"valor": sv, "color": sc, "total": PESO_EXTRA_VALOR * sv + PESO_EXTRA_COLOR * sc}


# ---------------------------------------------------------------- COMPARACIÓN
def sim_grupo(q, m):
    s = {}
    a, b = q["rel"], m["rel"]
    if a is None and b is None:
        s["espaciado"] = 1.0
    elif a is None or b is None:
        s["espaciado"] = 0.5
    else:
        s["espaciado"] = 1 - abs(a - b) / max(a, b, 1e-9) if max(a, b) > 0 else 1.0
    s["cuerdas"] = 1 - abs(q["n"] - m["n"]) / max(q["n"], m["n"], 1)
    u = q["colores"] | m["colores"]
    s["color"] = len(q["colores"] & m["colores"]) / len(u) if u else 1.0
    par = list(zip_longest(q["igualdad"], m["igualdad"]))
    s["igualdad"] = sum(x == y for x, y in par) / len(par) if par else 1.0
    s["subsidiarias"] = None if q["subs"] is None else \
        1 - abs(q["subs"] - m["subs"]) / max(q["subs"], m["subs"], 1)
    pe = {k: PESOS[k] for k in s if s[k] is not None}
    s["total"] = sum(s[k] * pe[k] for k in pe) / sum(pe.values())
    return s


def alinear(gq, gm):
    """Needleman-Wunsch sobre grupos: conserva el orden, tolera grupos de más/menos."""
    n, m = len(gq), len(gm)
    S = [[sim_grupo(gq[i], gm[j]) for j in range(m)] for i in range(n)]
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1): dp[i][0] = -PENALIDAD_HUECO * i
    for j in range(1, m + 1): dp[0][j] = -PENALIDAD_HUECO * j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            dp[i][j] = max(dp[i-1][j-1] + S[i-1][j-1]["total"], dp[i-1][j] - PENALIDAD_HUECO,
                           dp[i][j-1] - PENALIDAD_HUECO)
    pares, i, j = {}, n, m
    while i > 0 and j > 0:
        if abs(dp[i][j] - (dp[i-1][j-1] + S[i-1][j-1]["total"])) < 1e-9:
            pares[j-1] = (i-1, S[i-1][j-1]); i -= 1; j -= 1
        elif abs(dp[i][j] - (dp[i-1][j] - PENALIDAD_HUECO)) < 1e-9:
            i -= 1
        else:
            j -= 1
    return pares


def media(vals):
    return 100 * sum(vals) / len(vals) if vals else 0.0


def comparar(filas, gm, em=None, aplicar_extra=False):
    gq = construir_grupos(filas)
    if not gq:
        return None
    pares = alinear(gq, gm)
    por = {j + 1: (pares[j][1] if j in pares else None) for j in range(len(gm))}
    def val(g, k):
        return por[g][k] if por[g] else 0.0
    cuenta = [g for g in por if SEGMENTACION[g][2]]
    factor = math.sqrt(min(len(gq), len(gm)) / max(len(gq), len(gm)))
    ext = None
    if aplicar_extra and em:
        ek = extras_khipu(filas)
        ext = {o: sim_extra(ek[o], em[o]) for o in EXTRA}

    def bloque(srv, k):
        v = [val(g, k) for g in cuenta if SEGMENTACION[g][0] == srv]
        if ext and k == "total":
            v += [ext[o]["total"] for o in EXTRA if EXTRA[o][0] == srv]
        return media(v)
    totales = [val(g, "total") for g in cuenta]
    if ext:
        totales += [ext[o]["total"] for o in EXTRA]
    return {"extra": ext, "grupos_khipu": len(gq), "cuerdas_n1": sum(g["n"] for g in gq), "grupos": gq, "pares": pares,
            "por_grupo": por,
            "puntaje": factor * media(totales),
            "esp_total": media([val(g, "espaciado") for g in cuenta]),
            "esp_estatal": bloque("estatal", "espaciado"),
            "esp_local": bloque("local", "espaciado"),
            "estatal": bloque("estatal", "total"), "local": bloque("local", "total")}


# ---------------------------------------------------------------- SALIDA
def dibujar(grupos, etiquetas):
    """Cuerdas '|' con huecos proporcionales al espaciado relativo (3 espacios = promedio)."""
    linea = marca = ""
    for k, g in enumerate(grupos):
        linea += "|" * g["n"]
        marca += etiquetas[k].ljust(g["n"])[:g["n"]] if g["n"] else ""
        if k < len(grupos) - 1:
            h = 2 if g["rel"] is None else min(24, max(1, round(3 * g["rel"])))
            linea += " " * h; marca += " " * h
    return linea + "\n" + marca


def detalle(nombre, clave, r, gm):
    print(f"\n=== {clave[0]} (registro {clave[1]}, origen {nombre}) — puntaje {r['puntaje']:.1f}/100 ===")
    print(f"similitud de espaciados: total {r['esp_total']:.1f} | estatales {r['esp_estatal']:.1f} "
          f"| locales {r['esp_local']:.1f}")
    print(f"{'grupo del modelo':<30}{'cuerdas m/k':>12}{'esp.rel m/k':>14}{'sim.esp':>9}{'total':>7}")
    for j, s in r["por_grupo"].items():
        m = gm[j - 1]
        nombre_g = SEGMENTACION[j][1]
        if s is None:
            print(f"{nombre_g:<30}{m['n']:>6}/-{'':>16}(sin grupo equivalente)")
            continue
        q = r["grupos"][r["pares"][j - 1][0]]
        f = lambda x: "  -" if x is None else f"{x:.2f}"
        print(f"{nombre_g:<30}{str(m['n'])+'/'+str(q['n']):>12}{f(m['rel'])+' / '+f(q['rel']):>14}"
              f"{s['espaciado']:>9.2f}{s['total']:>7.2f}")
    if r.get("extra"):
        for o, e in r["extra"].items():
            print(f"{EXTRA[o][1]:<30} aplicada (khipu de sierra): sim.valor {e['valor']:.2f} | "
                  f"sim.color {e['color']:.2f} | total {e['total']:.2f}")
    else:
        print("cuerdas 25 y 26: omitidas (el khipu no es de la sierra o no tiene procedencia)")
    print("\nMODELO");  print(dibujar(gm, [ETIQUETA[i + 1] for i in range(len(gm))]))
    inv = {i: j for j, (i, _) in r["pares"].items()}
    print("KHIPU");   print(dibujar(r["grupos"], [ETIQUETA[inv[i] + 1] if i in inv else "·" for i in range(len(r["grupos"]))]))
    print("(" + LEYENDA + "; · grupo sin pareja)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", nargs="+", required=True)
    ap.add_argument("--modelo", default="modelo_huanuco.csv")
    ap.add_argument("--modelo-sqlite", help="sqlite del modelo; crea/actualiza el CSV")
    ap.add_argument("--tabla", default="cord")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--procedencia", nargs="+", help="CSV o SQLite con la procedencia de cada quipu")
    ap.add_argument("--proc-tabla", default="quipu", help="tabla (si --procedencia es SQLite)")
    ap.add_argument("--proc-id", default="quipu_id", help="columna con el id del quipu")
    ap.add_argument("--proc-col", default="provenance", help="columna con el texto de procedencia")
    ap.add_argument("--sierra-col", help="columna 0/1 que ya indica si es de la sierra (opcional)")
    ap.add_argument("--sierra-extra", nargs="*", default=[], help="términos extra que cuentan como sierra")
    ap.add_argument("--valor-extra", type=float, default=VALOR_EXTRA, help="valor de las cuerdas 25 y 26")
    ap.add_argument("--quipu", help="detalle de un quipu_id concreto")
    ap.add_argument("--salida", default="resultados_comparacion.csv")
    a = ap.parse_args()

    if a.modelo_sqlite:
        exportar_modelo_csv(a.modelo_sqlite, a.modelo)
    elif not os.path.exists(a.modelo):
        sys.exit(f"No existe {a.modelo}: indica --modelo-sqlite quipus__3_.sqlite")
    fm = [r for r in leer_modelo_csv(a.modelo) if r.get("quipu_id", ID_MODELO) == ID_MODELO]
    gm = construir_grupos(fm, es_modelo=True)
    print(f"Modelo: {len(fm)} cuerdas, {len(gm)} grupos, espaciados (cm): {[g['espaciado'] for g in gm]}")
    em = extras_modelo(fm, gm, a.valor_extra)
    print(f"Cuerdas 25 y 26 del modelo: valor {a.valor_extra:g} c/u (solo se comparan con khipus de la sierra)")
    tabla_proc = cargar_procedencia(a.procedencia, a.proc_tabla, a.proc_id, a.proc_col, a.sierra_col)

    fuentes = []
    for d in a.db:
        con, nom = conectar(d)
        try:
            fuentes.append((nom, leer_cuerdas(con, a.tabla)))
        except Exception as e:
            print(f"[aviso] {d}: {e}")
        con.close()
    fuentes.sort(key=lambda t: (-len(t[1][0]) if t[1] else 0, -len(t[1])))   # primero el esquema más rico

    vistos, res = set(), []
    for nom, filas in fuentes:
        grupos_k = defaultdict(list)
        for r in filas:
            grupos_k[(r["quipu_id"], r.get("record_index") or 1)].append(r)
        nuevos = 0
        for clave, fs in grupos_k.items():
            if clave[0] == ID_MODELO or clave in vistos:
                continue
            vistos.add(clave)
            proc, marca = procedencia_de(str(clave[0]).strip(), fs, tabla_proc)
            sierra = marca if marca is not None else es_sierra(proc, a.sierra_extra)
            r = comparar(fs, gm, em, aplicar_extra=sierra)
            if r:
                r["procedencia"], r["sierra"] = proc, sierra
                res.append((nom, clave, r)); nuevos += 1
        print(f"{nom}: {len(filas)} cuerdas, {len(grupos_k)} khipus, {nuevos} comparados nuevos "
              f"({len(grupos_k) - nuevos} ya estaban en otra fuente o son el modelo)")
    res.sort(key=lambda t: -t[2]["puntaje"])

    with open(a.salida, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["origen", "quipu_id", "registro", "puntaje", "esp_total", "esp_estatal", "esp_local",
                    "estatal", "local", "grupos_khipu", "cuerdas_nivel1", "procedencia", "sierra",
                    "sim_cuerda25", "sim_cuerda26"] +
                   [SEGMENTACION[j][1] for j in SEGMENTACION])
        for nom, c, r in res:
            w.writerow([nom, c[0], c[1]] + [f"{r[k]:.2f}" for k in ("puntaje", "esp_total", "esp_estatal", "esp_local", "estatal", "local")]
                       + [r["grupos_khipu"], r["cuerdas_n1"], r["procedencia"], "si" if r["sierra"] else "no",
                          f"{100 * r['extra'][25]['total']:.1f}" if r["extra"] else "",
                          f"{100 * r['extra'][26]['total']:.1f}" if r["extra"] else ""] +
                       [f"{100 * r['por_grupo'][j]['total']:.1f}" if r["por_grupo"][j] else "" for j in SEGMENTACION])
    n_sierra = sum(1 for _, _, r in res if r["sierra"])
    print(f"\nResultados completos: {a.salida} ({len(res)} khipus comparados; "
          f"{n_sierra} de la sierra con cuerdas 25-26, {len(res) - n_sierra} sin ellas)")

    top, usados = [], set()
    for t in res:                                  # el mejor registro de cada quipu
        if t[1][0] not in usados:
            usados.add(t[1][0]); top.append(t)
    print(f"\nTop {a.top} más parecidos al khipu de Huánuco:")
    print(f"{'#':<3}{'quipu':<9}{'puntaje':>8}{'esp.total':>10}{'esp.estatal':>12}{'esp.local':>10}{'grupos':>8}{'sierra':>8}")
    for i, (nom, c, r) in enumerate(top[:a.top], 1):
        print(f"{i:<3}{c[0]:<9}{r['puntaje']:>8.1f}{r['esp_total']:>10.1f}{r['esp_estatal']:>12.1f}{r['esp_local']:>10.1f}{r['grupos_khipu']:>8}{'sí' if r['sierra'] else 'no':>8}")
    mostrar = [t for t in res if t[1][0] == a.quipu][:1] if a.quipu else top[:a.top]
    for nom, c, r in mostrar:
        detalle(nom, c, r, gm)


if __name__ == "__main__":
    main()
