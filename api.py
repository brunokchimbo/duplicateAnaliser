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
    return jsonify({
        "success": True
    })


@api.post("/api/manter")
def manter():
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