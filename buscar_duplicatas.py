"""
Buscador de Imagens Duplicadas — script dedicado
==================================================

Separado do app principal (app_v7.py) de propósito: aqui não é necessário
carregar Stable Diffusion, GFPGAN ou Ollama. Só o CLIP é usado, para
comparar o conteúdo visual das imagens. Isso torna o script muito mais
rápido para abrir e mais leve em memória/VRAM.

O que ele faz:
  1. Varre uma pasta (recursivamente) e agrupa imagens visualmente
     duplicadas/similares usando embeddings CLIP (igual ao app_v7.py).
  2. Para cada imagem do grupo, extrai métricas de qualidade:
     resolução (largura x altura, em megapixels) e tamanho do arquivo.
  3. Marca automaticamente, em cada grupo, qual é a "melhor" (maior
     resolução; tamanho de arquivo usado como critério de desempate)
     e quais são as "piores" (candidatas a remoção).
  4. Exporta um Excel (.xlsx) com uma miniatura embutida em cada linha,
     todas as métricas e uma coluna de status (MELHOR / remover),
     agrupado visualmente por cor a cada grupo de duplicata.
  5. Oferece uma função separada para apagar as imagens marcadas como
     "piores", com confirmação explícita do usuário (nunca automático
     sem revisão).

Dependências (instalar antes de usar):
    pip install pillow openpyxl open_clip_torch

    Para usar GPU NVIDIA (CUDA) — recomendado para pastas com muitas
    imagens, bem mais rápido que CPU — instale o PyTorch com suporte a
    CUDA (troque "cu121" pela versão do CUDA da sua máquina; veja a
    versão exata em https://pytorch.org/get-started/locally/):
        pip uninstall torch
        pip install torch --index-url https://download.pytorch.org/whl/cu121

    Sem GPU, o comando abaixo instala a versão CPU (funciona, só mais lento):
        pip install torch

    O script detecta sozinho se há GPU CUDA disponível e avisa no início
    da execução qual dispositivo está sendo usado.

Uso (modo interativo — recomendado):
    python buscar_duplicatas.py
    -> abre um menu numerado: digite o número da opção e responda as perguntas.

Uso (modo direto, via linha de comando, opcional):
    python buscar_duplicatas.py "C:/Users/voce/Pictures" --threshold 0.92
    python buscar_duplicatas.py "C:/Users/voce/Pictures" --threshold 0.92 --excel relatorio.xlsx
    python buscar_duplicatas.py --aplicar-exclusao relatorio.xlsx

O fluxo recomendado é:
    1. Rodar o script (menu opção 1) para gerar o relatorio.xlsx.
    2. Abrir o Excel, revisar/ajustar a coluna "Acao" manualmente se quiser
       (ex: trocar "remover" por "manter" em alguma linha específica).
    3. Voltar ao menu (opção 2) e informar o Excel revisado para apagar
       só o que estiver marcado como "remover".
"""

import argparse
import pickle
import sys
import time
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

# No Windows, quando este script é importado por outro processo (ex: o
# servidor Flask do web_app.py) em vez de rodado direto num terminal, o
# stdout/stderr costumam herdar a codepage legada (cp1252), que não tem
# os caracteres usados na barra de progresso e quebra com UnicodeEncodeError.
# `reconfigure` (Python 3.7+) força UTF-8 e, como segurança extra, troca
# caracteres não suportados por "?" em vez de derrubar o processo.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

from PIL import Image as PILImage

EXTENSOES_VALIDAS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

THUMB_SIZE_PX = 120  # tamanho final da miniatura, em pixels, compatível com a altura da linha
ROW_HEIGHT_PT = 92    # altura da linha no Excel (points); ~1.33px por point
COR_GRUPO_PAR = "FFF2CC"
COR_GRUPO_IMPAR = "DDEBF7"
COR_MELHOR = "C6EFCE"
COR_REMOVER = "FFC7CE"

# Nome do arquivo de cache de embeddings, salvo na raiz da pasta analisada.
# Indexado por caminho relativo -> (mtime, tamanho, embedding), para nunca
# reprocessar pelo CLIP uma imagem que não mudou desde a última análise.
NOME_CACHE_EMBEDDINGS = ".cache_embeddings.pkl"

# Pastas que nunca devem ser varridas em busca de imagens (nem o cache nem
# a lixeira devem ser tratados como conteúdo a analisar).
PASTAS_IGNORADAS = {
    ".lixeira",
    ".git",
    "__pycache__"
}


# ---------------- BARRA DE PROGRESSO (utilitário genérico) ----------------

def barra_progresso(
    atual: int,
    total: int,
    inicio_tempo: float,
    prefixo: str = "",
    detalhe: str = "",
    largura: int = 30,
    finalizar: bool = False,
):
    """Imprime/atualiza uma barra de progresso em uma única linha do
    terminal (usa \\r para sobrescrever), mostrando:
      - porcentagem concluída
      - contagem atual/total
      - ETA estimado com base no tempo decorrido
      - um detalhe opcional (ex: nome do arquivo sendo processado)

    Quando `finalizar=True`, imprime uma quebra de linha no final (usado
    na última atualização de cada etapa, para não sobrescrever o próximo
    print solto que vier depois).
    """
    total = max(total, 1)  # evita divisão por zero
    fracao = min(atual / total, 1.0)
    preenchido = int(largura * fracao)
    barra = "#" * preenchido + "-" * (largura - preenchido)

    decorrido = time.time() - inicio_tempo
    if atual > 0 and fracao > 0:
        eta = decorrido / fracao - decorrido
        eta_str = f"ETA {int(eta // 60):02d}:{int(eta % 60):02d}"
    else:
        eta_str = "ETA --:--"

    linha = f"\r{prefixo} [{barra}] {fracao * 100:5.1f}% ({atual}/{total}) {eta_str}"
    if detalhe:
        # Limita o detalhe (ex: nome de arquivo) para não quebrar linha no terminal
        detalhe_curto = detalhe if len(detalhe) <= 40 else detalhe[:37] + "..."
        linha += f" — {detalhe_curto}"

    # Preenche com espaços para apagar resíduo de uma linha anterior mais longa
    sys.stdout.write(linha.ljust(120))
    sys.stdout.flush()

    if finalizar:
        sys.stdout.write("\n")
        sys.stdout.flush()


# ---------------- MODELO DE DADOS ----------------

@dataclass
class InfoImagem:
    caminho: Path
    largura: int = 0
    altura: int = 0
    tamanho_bytes: int = 0
    grupo: int = -1
    acao: str = "manter"  # "manter" (melhor) ou "remover" (pior)

    @property
    def megapixels(self) -> float:
        return round((self.largura * self.altura) / 1_000_000, 2)

    @property
    def tamanho_kb(self) -> float:
        return round(self.tamanho_bytes / 1024, 1)


# ---------------- CLIP (carregado só quando necessário) ----------------

def carregar_clip():
    """Import tardio: assim --aplicar-exclusao não precisa de torch/CLIP."""
    import torch
    import open_clip

    if torch.cuda.is_available():
        device = "cuda"
        nome_gpu = torch.cuda.get_device_name(0)
        print(f"GPU detectada: {nome_gpu}")
        print("Usando CUDA para o CLIP.")
    else:
        device = "cpu"
        print(
            "Nenhuma GPU CUDA detectada — usando CPU (mais lento).\n"
            "Se você tem GPU NVIDIA, confira se o PyTorch com suporte a "
            "CUDA está instalado (veja as instruções no topo deste arquivo)."
        )

    model, _, preprocess = open_clip.create_model_and_transforms(
        "ViT-B-32",
        pretrained="laion2b_s34b_b79k"
    )
    model = model.to(device).eval()

    # fp16 na GPU: usa metade da memória de vídeo e acelera bastante a
    # inferência, sem perda perceptível de precisão para esta tarefa
    # (comparar similaridade visual, não geração de imagem).
    if device == "cuda":
        model = model.half()

    return model, preprocess, device


def carregar_cache_embeddings(pasta_raiz: Path) -> dict:
    """Carrega o cache de embeddings salvo de uma análise anterior, se existir.
    Retorna um dict {caminho_relativo_str: (mtime, tamanho, tensor_embedding)}.
    Se o arquivo não existir, estiver corrompido, ou for de uma versão
    incompatível, retorna um dict vazio (não trava a análise, só recalcula
    tudo do zero como antes)."""

    caminho_cache = pasta_raiz / NOME_CACHE_EMBEDDINGS

    if not caminho_cache.exists():
        return {}

    try:
        with open(caminho_cache, "rb") as f:
            dados = pickle.load(f)
        if not isinstance(dados, dict):
            return {}
        return dados
    except Exception as e:
        print(f"Aviso: não foi possível ler o cache de embeddings ({e}). Recalculando tudo.")
        return {}


def salvar_cache_embeddings(pasta_raiz: Path, cache: dict):
    """Salva o cache em disco. Chamado tanto ao final da extração quanto
    periodicamente durante o processo (ver extrair_embeddings), para que
    uma queda de energia no meio do caminho não jogue fora o que já foi
    calculado até aquele ponto."""

    caminho_cache = pasta_raiz / NOME_CACHE_EMBEDDINGS
    caminho_tmp = caminho_cache.with_suffix(".pkl.tmp")

    try:
        # Escreve num arquivo temporário e só então renomeia (replace é
        # atômico na maioria dos sistemas de arquivo). Isso evita que uma
        # queda de luz BEM no meio da escrita deixe o cache corrompido —
        # na pior das hipóteses, perde-se só o cache.tmp, nunca o anterior.
        with open(caminho_tmp, "wb") as f:
            pickle.dump(cache, f)
        caminho_tmp.replace(caminho_cache)
    except Exception as e:
        sys.stdout.write("\n")
        print(f"Aviso: não foi possível salvar o cache de embeddings ({e}).")


def extrair_embeddings(caminhos, model, preprocess, device, pasta_raiz: Path = None):
    import torch

    # pasta_raiz é opcional para não quebrar quem chama extrair_embeddings
    # diretamente (ex: testes). Sem ela, o cache simplesmente não é usado.
    cache = carregar_cache_embeddings(pasta_raiz) if pasta_raiz else {}
    cache_inicial_tamanho = len(cache)
    reaproveitados = 0

    embeddings = {}
    dtype = torch.float16 if device == "cuda" else torch.float32
    total = len(caminhos)
    inicio = time.time()

    # Salva o progresso a cada N imagens novas processadas, e não só ao
    # final — assim uma queda de luz no meio das 4h só perde o intervalo
    # entre o último checkpoint e o momento da queda, não tudo.
    INTERVALO_SALVAR = 200
    desde_ultimo_save = 0

    for i, caminho in enumerate(caminhos):
        barra_progresso(
            atual=i,
            total=total,
            inicio_tempo=inicio,
            prefixo="Lendo imagens",
            detalhe=caminho.name,
        )

        chave = str(caminho.relative_to(pasta_raiz)) if pasta_raiz else str(caminho)

        try:
            stat = caminho.stat()
            mtime, tamanho = stat.st_mtime, stat.st_size
        except OSError:
            mtime, tamanho = None, None

        # Reaproveita do cache se o arquivo não mudou (mesmo mtime e tamanho)
        if chave in cache:
            mtime_cache, tamanho_cache, emb_cache = cache[chave]
            if mtime_cache == mtime and tamanho_cache == tamanho:
                embeddings[caminho] = emb_cache
                reaproveitados += 1
                continue

        try:
            img = PILImage.open(caminho).convert("RGB")
            tensor = preprocess(img).unsqueeze(0).to(device=device, dtype=dtype)

            with torch.no_grad():
                emb = model.encode_image(tensor)
                emb = emb / emb.norm(dim=-1, keepdim=True)

            # Sempre devolve em float32: a etapa de comparação (numpy/torch
            # em CPU) e o restante do script trabalham nessa precisão.
            emb_final = emb.squeeze(0).to(torch.float32).cpu()
            embeddings[caminho] = emb_final

            if pasta_raiz and mtime is not None:
                cache[chave] = (mtime, tamanho, emb_final)
                desde_ultimo_save += 1

        except Exception as e:
            # Limpa a linha da barra antes de imprimir o erro, senão o
            # erro fica colado/misturado com o texto da barra.
            sys.stdout.write("\n")
            print(f"  Erro em {caminho.name}: {e}")

        if pasta_raiz and desde_ultimo_save >= INTERVALO_SALVAR:
            salvar_cache_embeddings(pasta_raiz, cache)
            desde_ultimo_save = 0

    barra_progresso(
        atual=total,
        total=total,
        inicio_tempo=inicio,
        prefixo="Lendo imagens",
        detalhe="concluído",
        finalizar=True,
    )

    if pasta_raiz:
        salvar_cache_embeddings(pasta_raiz, cache)
        if reaproveitados:
            print(
                f"{reaproveitados}/{total} imagens reaproveitadas do cache "
                f"(não precisaram passar pelo CLIP de novo)."
            )

    return embeddings


# ---------------- METADADOS DE QUALIDADE ----------------

def coletar_info_qualidade(caminho: Path) -> InfoImagem:
    info = InfoImagem(caminho=caminho)

    try:
        info.tamanho_bytes = caminho.stat().st_size
    except OSError:
        info.tamanho_bytes = 0

    try:
        with PILImage.open(caminho) as img:
            info.largura, info.altura = img.size
    except Exception as e:
        # Quebra a linha primeiro: assim o aviso não fica colado/misturado
        # com o texto da barra de progresso que está sendo sobrescrita.
        sys.stdout.write("\n")
        print(f"  Aviso: não foi possível ler dimensões de {caminho.name}: {e}")

    return info


def ordenar_e_marcar_grupo(infos_grupo: list[InfoImagem]):
    """Ordena por resolução (desc), tamanho de arquivo como desempate.
    A primeira posição é a 'melhor' (manter); as demais são 'remover'."""

    infos_grupo.sort(
        key=lambda i: (i.largura * i.altura, i.tamanho_bytes),
        reverse=True
    )

    for idx, info in enumerate(infos_grupo):
        info.acao = "manter" if idx == 0 else "remover"


# ---------------- AGRUPAMENTO POR SIMILARIDADE ----------------

def buscar_duplicatas(pasta: Path, threshold: float) -> list[list[InfoImagem]]:
    arquivos = sorted([
        p for p in pasta.rglob("*")
        if (
            p.suffix.lower() in EXTENSOES_VALIDAS
            and not any(parte in PASTAS_IGNORADAS for parte in p.parts)
        )
    ])

    if len(arquivos) < 2:
        print("A pasta precisa ter ao menos 2 imagens.")
        return []

    print(f"{len(arquivos)} imagens encontradas. Calculando embeddings CLIP...")

    model, preprocess, device = carregar_clip()
    embeddings = extrair_embeddings(arquivos, model, preprocess, device, pasta_raiz=pasta)

    paths = list(embeddings.keys())
    n = len(paths)
    if n < 2:
        print("Menos de 2 imagens puderam ser processadas.")
        return []

    import torch
    import numpy as np

    vetores = torch.stack([embeddings[p] for p in paths])

    # Para volumes grandes (milhares de imagens), comparar tudo contra
    # tudo de uma vez consumiria memória demais (N x N floats). Processa
    # em blocos (chunks) de linhas, o que mantém o uso de memória baixo
    # e ainda assim evita laços Python par-a-par.
    CHUNK = 512
    pares_encontrados = []  # lista de (i, j) com similaridade >= threshold

    print("Comparando similaridades...")
    inicio_comparacao = time.time()

    for inicio in range(0, n, CHUNK):
        fim = min(inicio + CHUNK, n)
        bloco = vetores[inicio:fim]

        with torch.no_grad():
            sim_bloco = torch.mm(bloco, vetores.T).numpy()  # (chunk, n)

        for offset_local, i in enumerate(range(inicio, fim)):
            linha = sim_bloco[offset_local]
            # só considera j > i para não duplicar pares e ignorar a diagonal
            candidatos = np.where(linha[i + 1:] >= threshold)[0]
            for c in candidatos:
                j = i + 1 + int(c)
                pares_encontrados.append((i, j))

        barra_progresso(
            atual=fim,
            total=n,
            inicio_tempo=inicio_comparacao,
            prefixo="Comparando",
            detalhe=f"{len(pares_encontrados)} pares similares até agora",
        )

    barra_progresso(
        atual=n,
        total=n,
        inicio_tempo=inicio_comparacao,
        prefixo="Comparando",
        detalhe="concluído",
        finalizar=True,
    )

    if not pares_encontrados:
        print("Nenhuma duplicata encontrada com esse threshold.")
        return []

    # Union-Find: agrupa todos os pares conectados em O(N) amortizado,
    # em vez de varrer a lista de grupos a cada par (lento com muitos grupos).
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for i, j in pares_encontrados:
        union(i, j)

    grupos_por_raiz: dict[int, set] = {}
    indices_em_grupo = set()

    for i, j in pares_encontrados:
        indices_em_grupo.add(i)
        indices_em_grupo.add(j)

    for idx in indices_em_grupo:
        raiz = find(idx)
        grupos_por_raiz.setdefault(raiz, set()).add(paths[idx])

    grupos_paths = list(grupos_por_raiz.values())

    print(f"{len(grupos_paths)} grupo(s) de duplicatas encontrados. Coletando metadados...")

    grupos_info = []
    total_imgs_grupos = sum(len(g) for g in grupos_paths)
    processadas = 0
    inicio_metadados = time.time()

    for grupo_idx, grupo_paths in enumerate(grupos_paths):
        infos = []
        for p in sorted(grupo_paths):
            barra_progresso(
                atual=processadas,
                total=total_imgs_grupos,
                inicio_tempo=inicio_metadados,
                prefixo="Coletando metadados",
                detalhe=p.name,
            )
            infos.append(coletar_info_qualidade(p))
            processadas += 1

        for info in infos:
            info.grupo = grupo_idx
        ordenar_e_marcar_grupo(infos)
        grupos_info.append(infos)

    barra_progresso(
        atual=total_imgs_grupos,
        total=total_imgs_grupos,
        inicio_tempo=inicio_metadados,
        prefixo="Coletando metadados",
        detalhe="concluído",
        finalizar=True,
    )

    return grupos_info


# ---------------- EXPORTAÇÃO EXCEL ----------------

def gerar_excel(grupos_info: list[list[InfoImagem]], destino: Path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.drawing.spreadsheet_drawing import OneCellAnchor, AnchorMarker
    from openpyxl.drawing.xdr import XDRPositiveSize2D
    from openpyxl.utils.units import pixels_to_EMU
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    sheet = wb.active
    sheet.title = "Duplicatas"

    cabecalho = [
        "Grupo", "Miniatura", "Arquivo", "Caminho completo",
        "Largura", "Altura", "Megapixels", "Tamanho (KB)", "Ação"
    ]
    sheet.append(cabecalho)

    for col_idx in range(1, len(cabecalho) + 1):
        cel = sheet.cell(row=1, column=col_idx)
        cel.font = Font(bold=True, color="FFFFFF")
        cel.fill = PatternFill("solid", start_color="404040")
        cel.alignment = Alignment(horizontal="center", vertical="center")

    larguras = [8, 22, 28, 55, 9, 9, 11, 13, 11]
    for col_idx, largura in enumerate(larguras, start=1):
        sheet.column_dimensions[get_column_letter(col_idx)].width = largura

    linha = 2
    total_linhas = sum(len(g) for g in grupos_info)
    processadas_excel = 0
    inicio_excel = time.time()

    for grupo_idx, infos in enumerate(grupos_info):
        cor_grupo = COR_GRUPO_PAR if grupo_idx % 2 == 0 else COR_GRUPO_IMPAR

        for info in infos:
            barra_progresso(
                atual=processadas_excel,
                total=total_linhas,
                inicio_tempo=inicio_excel,
                prefixo="Gerando Excel",
                detalhe=info.caminho.name,
            )
            processadas_excel += 1

            sheet.row_dimensions[linha].height = ROW_HEIGHT_PT

            sheet.cell(row=linha, column=1, value=grupo_idx + 1).alignment = Alignment(vertical="center", horizontal="center")
            sheet.cell(row=linha, column=3, value=info.caminho.name).alignment = Alignment(vertical="center")
            sheet.cell(row=linha, column=4, value=str(info.caminho)).alignment = Alignment(vertical="center")
            sheet.cell(row=linha, column=5, value=info.largura).alignment = Alignment(vertical="center", horizontal="center")
            sheet.cell(row=linha, column=6, value=info.altura).alignment = Alignment(vertical="center", horizontal="center")
            sheet.cell(row=linha, column=7, value=info.megapixels).alignment = Alignment(vertical="center", horizontal="center")
            sheet.cell(row=linha, column=8, value=info.tamanho_kb).alignment = Alignment(vertical="center", horizontal="center")

            cel_acao = sheet.cell(row=linha, column=9, value=info.acao)
            cel_acao.alignment = Alignment(horizontal="center", vertical="center")
            cel_acao.font = Font(bold=True)

            if info.acao == "manter":
                cel_acao.fill = PatternFill("solid", start_color=COR_MELHOR)
                cel_acao.value = "MELHOR"
            else:
                cel_acao.fill = PatternFill("solid", start_color=COR_REMOVER)
                cel_acao.value = "remover"

            for col_idx in (1, 3, 4, 5, 6, 7, 8):
                sheet.cell(row=linha, column=col_idx).fill = PatternFill(
                    "solid", start_color=cor_grupo
                )

            try:
                with PILImage.open(info.caminho) as img:
                    img = img.convert("RGB")
                    img.thumbnail((THUMB_SIZE_PX, THUMB_SIZE_PX))
                    buf = BytesIO()
                    img.save(buf, format="PNG")
                    buf.seek(0)

                    largura_final, altura_final = img.size

                xl_img = XLImage(buf)

                # Ancora em célula fixa (coluna B = índice 1) com tamanho
                # explícito em EMU, calculado a partir das dimensões reais
                # da miniatura já redimensionada — assim nunca "vaza" para
                # fora da célula, independente do tamanho original da foto.
                marker = AnchorMarker(col=1, colOff=pixels_to_EMU(4), row=linha - 1, rowOff=pixels_to_EMU(4))
                tamanho = XDRPositiveSize2D(
                    pixels_to_EMU(largura_final),
                    pixels_to_EMU(altura_final)
                )
                xl_img.anchor = OneCellAnchor(_from=marker, ext=tamanho)

                sheet.add_image(xl_img)
            except Exception as e:
                sys.stdout.write("\n")
                sheet.cell(row=linha, column=2, value=f"(erro: {e})")

            linha += 1

        linha += 1  # linha em branco entre grupos

    barra_progresso(
        atual=total_linhas,
        total=total_linhas,
        inicio_tempo=inicio_excel,
        prefixo="Gerando Excel",
        detalhe="concluído",
        finalizar=True,
    )

    sheet.freeze_panes = "A2"

    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True

    print("Salvando arquivo Excel (pode levar um momento com muitas miniaturas)...")
    wb.save(destino)
    print(f"Excel gerado: {destino.resolve()}")


# ---------------- RELATÓRIO TEXTO (resumo no terminal) ----------------

def imprimir_resumo(grupos_info: list[list[InfoImagem]]):
    total_imgs = sum(len(g) for g in grupos_info)
    total_remover = sum(1 for g in grupos_info for i in g if i.acao == "remover")

    print("\n" + "-" * 55)
    print(f"Grupos de duplicatas: {len(grupos_info)}")
    print(f"Imagens envolvidas: {total_imgs}")
    print(f"Candidatas a remoção (qualidade inferior): {total_remover}")
    print("-" * 55)

    for idx, grupo in enumerate(grupos_info):
        print(f"\nGrupo {idx + 1}:")
        for info in grupo:
            marca = "* MELHOR " if info.acao == "manter" else "  remover"
            print(
                f"  [{marca}] {info.caminho.name}  "
                f"({info.largura}x{info.altura}, {info.megapixels} MP, "
                f"{info.tamanho_kb} KB)"
            )


# ---------------- EXCLUSÃO BASEADA NO EXCEL REVISADO ----------------

def aplicar_exclusao_do_excel(caminho_excel: Path, confirmar: bool = True):
    from openpyxl import load_workbook

    wb = load_workbook(caminho_excel, data_only=True)
    sheet = wb.active

    candidatos = []

    for row in sheet.iter_rows(min_row=2, values_only=True):
        if row is None or row[3] is None:
            continue

        caminho_completo, acao = row[3], row[8]

        if not acao:
            continue

        if str(acao).strip().lower() in ("remover", "remove", "pior"):
            candidatos.append(Path(caminho_completo))

    if not candidatos:
        print("Nenhuma linha marcada como 'remover' no Excel.")
        return

    print(f"\n{len(candidatos)} arquivo(s) marcados para remoção:")
    for c in candidatos:
        existe = "OK" if c.exists() else "NÃO ENCONTRADO"
        print(f"  [{existe}] {c}")

    if confirmar:
        resposta = input(
            f"\nConfirma a exclusão PERMANENTE desses {len(candidatos)} "
            f"arquivo(s)? Digite 'sim' para confirmar: "
        ).strip().lower()

        if resposta != "sim":
            print("Cancelado. Nenhum arquivo foi apagado.")
            return

    apagados, erros = [], []

    for c in candidatos:
        try:
            c.unlink()
            apagados.append(c.name)
        except FileNotFoundError:
            erros.append(f"{c.name}: já não existia")
        except Exception as e:
            erros.append(f"{c.name}: {e}")

    print(f"\n{len(apagados)} arquivo(s) apagado(s).")
    if erros:
        print(f"{len(erros)} erro(s):")
        for e in erros:
            print(f"  {e}")


# ---------------- MENU INTERATIVO ----------------

def perguntar_texto(pergunta: str, padrao: str = "") -> str:
    sufixo = f" [{padrao}]" if padrao else ""
    resposta = input(f"{pergunta}{sufixo}: ").strip()
    return resposta if resposta else padrao


def perguntar_numero(pergunta: str, padrao: float, minimo: float, maximo: float) -> float:
    while True:
        resposta = input(f"{pergunta} [{padrao}]: ").strip()
        if not resposta:
            return padrao
        try:
            valor = float(resposta)
        except ValueError:
            print("  Digite um número válido.")
            continue
        if not (minimo <= valor <= maximo):
            print(f"  Digite um valor entre {minimo} e {maximo}.")
            continue
        return valor


def escolher_opcao(titulo: str, opcoes: list[str]) -> int:
    """Mostra um menu numerado e retorna o índice (0-based) escolhido."""
    print(f"\n{titulo}")
    for i, opcao in enumerate(opcoes, start=1):
        print(f"  {i}. {opcao}")

    while True:
        resposta = input(f"Digite o número (1-{len(opcoes)}): ").strip()
        if resposta.isdigit() and 1 <= int(resposta) <= len(opcoes):
            return int(resposta) - 1
        print(f"  Opção inválida. Digite um número de 1 a {len(opcoes)}.")


def menu_buscar_duplicatas():
    print("\n=== Buscar imagens duplicadas ===")

    while True:
        pasta_str = perguntar_texto("Caminho da pasta com as imagens")
        pasta = Path(pasta_str)
        if pasta.is_dir():
            break
        print(f"  Pasta não encontrada: {pasta}")

    print(
        "\nThreshold de similaridade (0.80 a 0.99):\n"
        "  0.98-0.99 = só cópias exatas/redimensionadas\n"
        "  0.92-0.97 = duplicatas com pequenas diferenças\n"
        "  0.85-0.91 = imagens muito parecidas (mesma cena)"
    )
    threshold = perguntar_numero("Threshold", padrao=0.92, minimo=0.80, maximo=0.99)

    nome_excel = perguntar_texto("Nome do arquivo Excel de saída", padrao="duplicatas.xlsx")
    if not nome_excel.lower().endswith(".xlsx"):
        nome_excel += ".xlsx"

    grupos_info = buscar_duplicatas(pasta, threshold)

    if not grupos_info:
        return

    imprimir_resumo(grupos_info)
    destino = Path(nome_excel)
    gerar_excel(grupos_info, destino)

    print(f"\nAbra '{destino.resolve()}', revise a coluna 'Ação' se quiser, e volte ao menu")
    print("para usar a opção 'Aplicar exclusão a partir de um Excel revisado'.")


def menu_aplicar_exclusao():
    print("\n=== Aplicar exclusão a partir de um Excel revisado ===")

    while True:
        caminho_str = perguntar_texto("Caminho do arquivo Excel revisado")
        caminho_excel = Path(caminho_str)
        if caminho_excel.is_file():
            break
        print(f"  Arquivo não encontrado: {caminho_excel}")

    aplicar_exclusao_do_excel(caminho_excel, confirmar=True)


def menu_principal():
    print("=" * 55)
    print("  Buscador de Imagens Duplicadas")
    print("=" * 55)

    while True:
        escolha = escolher_opcao(
            "O que você quer fazer?",
            [
                "Buscar duplicatas e gerar relatório Excel",
                "Aplicar exclusão a partir de um Excel já revisado",
                "Sair",
            ]
        )

        if escolha == 0:
            menu_buscar_duplicatas()
        elif escolha == 1:
            menu_aplicar_exclusao()
        else:
            print("Até mais!")
            return

        input("\nPressione Enter para voltar ao menu...")
        print()


# ---------------- CLI ----------------

def main():
    parser = argparse.ArgumentParser(
        description="Busca imagens duplicadas/similares e exporta relatório em Excel."
    )
    parser.add_argument("pasta", nargs="?", help="Pasta com as imagens a analisar")
    parser.add_argument(
        "--threshold", type=float, default=0.92,
        help="Limiar de similaridade CLIP (0.80-0.99). Padrão: 0.92"
    )
    parser.add_argument(
        "--excel", type=str, default="duplicatas.xlsx",
        help="Nome do arquivo Excel de saída. Padrão: duplicatas.xlsx"
    )
    parser.add_argument(
        "--aplicar-exclusao", type=str, metavar="EXCEL",
        help="Em vez de buscar, lê um Excel já revisado e apaga as linhas marcadas 'remover'"
    )
    parser.add_argument(
        "--sem-confirmacao", action="store_true",
        help="Usado com --aplicar-exclusao: não pede confirmação (use com cuidado!)"
    )

    args = parser.parse_args()

    # Sem nenhum argumento -> abre o menu interativo (modo padrão)
    if not args.pasta and not args.aplicar_exclusao:
        menu_principal()
        return

    if args.aplicar_exclusao:
        aplicar_exclusao_do_excel(
            Path(args.aplicar_exclusao),
            confirmar=not args.sem_confirmacao
        )
        return

    pasta = Path(args.pasta)
    if not pasta.is_dir():
        print(f"Pasta não encontrada: {pasta}")
        sys.exit(1)

    grupos_info = buscar_duplicatas(pasta, args.threshold)

    if not grupos_info:
        return

    imprimir_resumo(grupos_info)
    gerar_excel(grupos_info, Path(args.excel))

    print(
        "\nRevise o Excel, ajuste a coluna 'Ação' se quiser, e rode:\n"
        f'  python buscar_duplicatas.py --aplicar-exclusao "{args.excel}"\n'
        "para apagar o que estiver marcado como 'remover'."
    )


if __name__ == "__main__":
    main()