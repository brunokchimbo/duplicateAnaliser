from pathlib import Path
from shutil import move
import os
import tkinter as tk
from tkinter import filedialog
from flask import Blueprint, request, jsonify, send_file, abort
from services.duplicate_service import DuplicateService

api = Blueprint("api", __name__)
service = DuplicateService()

# Mantém as últimas remoções para permitir desfazer
UNDO_STACK = []

# pasta raiz selecionada na análise (onde a .lixeira será criada)
PASTA_ANALISE = None


@api.get("/api/checkpoint")
def checkpoint():
    """Verifica se já existe uma análise salva (possivelmente revisada
    parcialmente) para a pasta informada. O frontend usa isso ao carregar
    a página, ou antes de iniciar uma nova análise, para oferecer
    'retomar' em vez de reprocessar tudo do zero."""

    pasta = request.args.get("pasta")
    if not pasta:
        abort(400)

    dados = service.checkpoint_existente(pasta)
    if dados is None:
        return jsonify({"existe": False})

    total_imagens = sum(len(g["imagens"]) for g in dados["grupos"])

    return jsonify({
        "existe": True,
        "threshold": dados["threshold"],
        "timestamp": dados["timestamp"],
        "total_grupos": len(dados["grupos"]),
        "total_imagens": total_imagens,
    })


@api.post("/api/retomar")
def retomar():
    """Carrega os grupos de um checkpoint existente, sem rodar a análise
    de novo. Define PASTA_ANALISE igual a /api/analisar faz, para que a
    lixeira continue indo para o lugar certo."""

    global PASTA_ANALISE
    dados = request.get_json()
    pasta = dados["pasta"]

    PASTA_ANALISE = Path(pasta)

    try:
        grupos = service.carregar_checkpoint(pasta)
    except FileNotFoundError:
        return jsonify({"erro": "Nenhum checkpoint encontrado para esta pasta."}), 404

    return jsonify(grupos)


@api.post("/api/analisar")
def analisar():
    global PASTA_ANALISE
    dados = request.get_json()
    pasta = dados["pasta"]
    threshold = float(dados["threshold"])

    # guarda a pasta raiz para ser usada depois como destino da lixeira
    PASTA_ANALISE = Path(pasta)

    grupos = service.analisar(
        pasta,
        threshold
    )
    return jsonify(grupos)


@api.get("/api/imagem")
def imagem():
    caminho = request.args.get("arquivo")
    if not caminho:
        abort(400)
    arquivo = Path(caminho)
    if not arquivo.exists():
        abort(404)
    return send_file(
        arquivo,
        conditional=True
    )


@api.post("/api/remover")
def remover():
    caminho = Path(request.get_json()["arquivo"])
    if not caminho.exists():
        return jsonify({
            "erro": "Arquivo não encontrado."
        }), 404

    # usa a pasta raiz da análise como base da lixeira;
    # se por algum motivo ela não estiver definida, cai de volta
    # para a pasta do próprio arquivo (comportamento antigo)
    raiz = PASTA_ANALISE if PASTA_ANALISE else caminho.parent

    pasta_lixeira = raiz / ".lixeira"
    pasta_lixeira.mkdir(exist_ok=True)

    destino = pasta_lixeira / caminho.name
    contador = 1
    while destino.exists():
        destino = pasta_lixeira / (
            f"{caminho.stem}_{contador}{caminho.suffix}"
        )
        contador += 1

    move(str(caminho), str(destino))

    UNDO_STACK.append({
        "origem": str(caminho),
        "destino": str(destino)
    })

    # sincroniza o checkpoint: remove essa imagem (e o grupo, se sobrar
    # 1 ou menos) para que um F5 ou uma queda de luz depois disso não
    # façam a imagem já removida reaparecer na revisão
    if PASTA_ANALISE:
        service.remover_imagem_do_checkpoint(PASTA_ANALISE, str(caminho))

    return jsonify({
        "success": True
    })


@api.post("/api/desfazer")
def desfazer():
    if not UNDO_STACK:
        return jsonify({
            "success": False
        })
    ultimo = UNDO_STACK.pop()
    move(
        ultimo["destino"],
        ultimo["origem"]
    )

    # Nota: o desfazer devolve o arquivo físico para o lugar original,
    # mas não tenta reconstruir a posição exata da imagem dentro dos
    # grupos do checkpoint (isso exigiria saber a qual grupo ela
    # pertencia). Por segurança, o checkpoint não é alterado aqui — na
    # pior das hipóteses, ao reabrir a tela essa imagem específica não
    # aparece de volta no grupo, mas o arquivo já está de volta na pasta
    # original e não foi perdido.

    return jsonify({
        "success": True
    })


@api.post("/api/manter")
def manter():
    """Marca uma imagem como 'manter' (e as demais do mesmo grupo como
    'remover'), sincronizando essa decisão no checkpoint salvo em disco —
    assim o progresso da revisão também sobrevive a uma queda de luz ou
    F5, não só o resultado da análise."""

    dados = request.get_json() or {}
    caminho = dados.get("arquivo")

    if PASTA_ANALISE and caminho:
        service.marcar_acao(PASTA_ANALISE, caminho, "manter")

    return jsonify({
        "success": True
    })


@api.post("/api/abrir-explorer")
def explorer():
    dados = request.get_json()
    arquivo = Path(dados["arquivo"])
    if arquivo.exists():
        os.system(f'explorer /select,"{arquivo}"')
    return jsonify({
        "success": True
    })


@api.get("/api/escolher-pasta")
def escolher_pasta():
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    pasta = filedialog.askdirectory()
    root.destroy()
    return jsonify({
        "pasta": pasta
    })