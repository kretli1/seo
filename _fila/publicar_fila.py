#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""publicar_fila.py · roda dentro do GitHub Action do repositório do blog (só stdlib).

Gerado pelo aiox-blog-seo (scripts/repo_blog/publicar_fila.py). Não edite no repositório do blog:
o gerador sobrescreve a cada build.

    python _fila/publicar_fila.py [--agora 2026-12-01T14:05Z] [--lote ARQ] [--raiz PASTA]
    python _fila/publicar_fila.py --ping --lote ARQ        # depois do deploy: IndexNow das URLs novas

Modo publicar (padrão): para cada _fila/{hora}/{slug}/meta.json com publicar_utc <= agora
  1. move index.html (e o que mais houver, menos card.html e meta.json) para /{slug}/
  2. insere card.html logo depois de <!--recentes:inicio--> na home e nos hubs do post (meta.hubs),
     respeitando max_cards_home na home
  3. acrescenta a URL no sitemap.xml (com lastmod) se ainda não estiver lá
  4. apaga a pasta da fila e grava o lote (URLs novas + home + hubs) em --lote
Modo --ping: lê --lote e manda as URLs para api.indexnow.org (Bing, Yandex e outros consomem IndexNow).
  Com modo_teste: true no _fila/config.json (ou no lote) o ping NUNCA acontece.
base_path do config.json (ex. /seo) entra nas URLs do sitemap e do lote; o card.html já vem prefixado.
Exit 0 sempre que não houver erro de arquivo; falha de rede no ping só avisa.
"""
import argparse
import datetime
import json
import os
import re
import shutil
import sys
import urllib.request

CARD_RE = re.compile(r"<!--card:([^>]*?)-->.*?<!--/card-->", re.S)


def agora_utc(valor=None):
    if valor:
        dt = datetime.datetime.fromisoformat(valor.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone.utc)
    return datetime.datetime.now(datetime.timezone.utc)


def ler(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def gravar(p, txt):
    with open(p, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(txt)


def inserir_card(caminho, card, slug, limite=None):
    if not os.path.isfile(caminho):
        print("[aviso] {} não existe; card não inserido".format(caminho))
        return False
    html = ler(caminho)
    ini, fim = "<!--recentes:inicio-->", "<!--recentes:fim-->"
    a, b = html.find(ini), html.find(fim)
    if a == -1 or b == -1 or b < a:
        print("[aviso] {} sem marcadores recentes; card não inserido".format(caminho))
        return False
    miolo = html[a + len(ini):b]
    if "<!--card:{}-->".format(slug) in miolo:
        return False
    cards = [m.group(0) for m in CARD_RE.finditer(miolo)]
    cards.insert(0, card.strip())
    if limite:
        cards = cards[:int(limite)]
    html = html[:a + len(ini)] + "\n" + "\n".join(cards) + "\n" + html[b:]
    gravar(caminho, html)
    return True


def adicionar_sitemap(caminho, url, lastmod):
    if not os.path.isfile(caminho):
        print("[aviso] sitemap.xml não existe")
        return
    xml = ler(caminho)
    if "<loc>{}</loc>".format(url) in xml:
        return
    linha = "<url><loc>{}</loc>{}</url>\n".format(url, "<lastmod>{}</lastmod>".format(lastmod) if lastmod else "")
    xml = xml.replace("</urlset>", linha + "</urlset>")
    gravar(caminho, xml)


def publicar(raiz, agora, lote_path):
    fila = os.path.join(raiz, "_fila")
    cfg_p = os.path.join(fila, "config.json")
    cfg = json.loads(ler(cfg_p)) if os.path.isfile(cfg_p) else {}
    base = "https://{}{}".format(cfg.get("dominio", ""), cfg.get("base_path") or "").rstrip("/")
    novos, tocadas = [], set()
    if not os.path.isdir(fila):
        print("fila vazia")
        return novos
    metas = []
    for hora in sorted(os.listdir(fila)):
        ph = os.path.join(fila, hora)
        if not os.path.isdir(ph):
            continue
        for slug in sorted(os.listdir(ph)):
            mp = os.path.join(ph, slug, "meta.json")
            if os.path.isfile(mp):
                metas.append((mp, json.loads(ler(mp))))
    metas.sort(key=lambda x: x[1].get("publicar_utc", ""))
    for mp, meta in metas:
        quando = agora_utc(meta["publicar_utc"])
        if quando > agora:
            continue
        pasta = os.path.dirname(mp)
        slug = meta["slug"]
        destino = os.path.join(raiz, slug)
        os.makedirs(destino, exist_ok=True)
        for nome in os.listdir(pasta):
            if nome in ("card.html", "meta.json"):
                continue
            shutil.move(os.path.join(pasta, nome), os.path.join(destino, nome))
        card = ler(os.path.join(pasta, "card.html")) if os.path.isfile(os.path.join(pasta, "card.html")) else ""
        if card:
            if inserir_card(os.path.join(raiz, "index.html"), card, slug, cfg.get("max_cards_home")):
                tocadas.add(base + "/")
            for hub in meta.get("hubs") or []:
                if inserir_card(os.path.join(raiz, hub, "index.html"), card, slug):
                    tocadas.add("{}/{}/".format(base, hub))
        url = meta.get("url") or "{}/{}/".format(base, slug)
        adicionar_sitemap(os.path.join(raiz, "sitemap.xml"), url, meta.get("lastmod"))
        shutil.rmtree(pasta)
        novos.append(url)
        print("[publicado] {} ({})".format(slug, meta["publicar_utc"]))
    for hora in os.listdir(fila):
        ph = os.path.join(fila, hora)
        if os.path.isdir(ph) and not os.listdir(ph):
            os.rmdir(ph)
    lote = {"dominio": cfg.get("dominio"), "indexnow_key": cfg.get("indexnow_key"),
            "modo_teste": bool(cfg.get("modo_teste")),
            "urls": novos + sorted(tocadas - set(novos))}
    if lote_path:
        gravar(lote_path, json.dumps(lote, indent=2) + "\n")
    print("{} post(s) publicado(s)".format(len(novos)))
    saida_gh = os.environ.get("GITHUB_OUTPUT")
    if saida_gh:
        with open(saida_gh, "a", encoding="utf-8") as fh:
            fh.write("publicados={}\n".format(len(novos)))
    return novos


def modo_teste_ligado(raiz):
    cfg_p = os.path.join(raiz, "_fila", "config.json")
    try:
        return bool(json.loads(ler(cfg_p)).get("modo_teste")) if os.path.isfile(cfg_p) else False
    except ValueError:
        return False


def ping(lote_path, raiz=None):
    # site de teste nunca avisa buscador: vale o config.json do repositório OU a marca no lote
    if raiz and modo_teste_ligado(raiz):
        print("modo_teste ligado em _fila/config.json: ping IndexNow pulado")
        return
    if not lote_path or not os.path.isfile(lote_path):
        print("[aviso] lote inexistente; nada para avisar")
        return
    lote = json.loads(ler(lote_path))
    if lote.get("modo_teste"):
        print("modo_teste ligado no lote: ping IndexNow pulado")
        return
    urls, chave, dom = lote.get("urls") or [], lote.get("indexnow_key"), lote.get("dominio")
    if not urls:
        print("sem URLs novas")
        return
    if not chave or not dom:
        print("[aviso] sem indexnow_key ou domínio em _fila/config.json; ping pulado")
        return
    corpo = json.dumps({"host": dom, "key": chave, "keyLocation": "https://{}/{}.txt".format(dom, chave),
                        "urlList": urls[:10000]}).encode("utf-8")
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=corpo, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            print("IndexNow: HTTP {} para {} URL(s)".format(r.status, len(urls)))
    except Exception as e:  # rede não derruba o workflow
        print("[aviso] IndexNow falhou: {}".format(e))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raiz", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--agora")
    ap.add_argument("--lote")
    ap.add_argument("--ping", action="store_true")
    a = ap.parse_args()
    if a.ping:
        ping(a.lote, a.raiz)
        return
    publicar(a.raiz, agora_utc(a.agora), a.lote)


if __name__ == "__main__":
    sys.exit(main())
