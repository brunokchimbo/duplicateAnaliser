import json
import time
from pathlib import Path

from buscar_duplicatas import buscar_duplicatas

# Nome do arquivo de checkpoint, salvo na raiz da pasta analisada.
# Guarda os grupos já calculados + o estado atual da revisão (o que o
# usuário já marcou como manter/remover), para que uma queda de luz ou
# um simples F5 no navegador não exijam rodar a análise inteira de novo.
NOME_CHECKPOINT = ".checkpoint_analise.json"


class DuplicateService:

    def _caminho_checkpoint(self, pasta) -> Path:
        return Path(pasta) / NOME_CHECKPOINT

    def _salvar_checkpoint(self, pasta, threshold, grupos):
        """Salva o estado atual da análise em disco. Escreve num arquivo
        temporário e troca com replace() (atômico), para nunca deixar um
        checkpoint corrompido pela metade se a luz cair durante a escrita."""

        checkpoint = {
            "pasta": str(pasta),
            "threshold": threshold,
            "timestamp": time.time(),
            "grupos": grupos,
        }

        caminho = self._caminho_checkpoint(pasta)
        caminho_tmp = caminho.with_suffix(".json.tmp")

        try:
            with open(caminho_tmp, "w", encoding="utf-8") as f:
                json.dump(checkpoint, f, ensure_ascii=False, indent=2)
            caminho_tmp.replace(caminho)
        except OSError as e:
            print(f"Aviso: não foi possível salvar o checkpoint da análise ({e}).")

    def checkpoint_existente(self, pasta):
        """Retorna o checkpoint salvo para essa pasta (dict completo, com
        pasta/threshold/timestamp/grupos), ou None se não existir ou
        estiver corrompido. Usado pelo frontend para oferecer 'retomar'
        em vez de reanalisar do zero."""

        caminho = self._caminho_checkpoint(pasta)

        if not caminho.exists():
            return None

        try:
            with open(caminho, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, json.JSONDecodeError):
            return None

    def carregar_checkpoint(self, pasta):
        """Retorna só os grupos de um checkpoint existente, no mesmo
        formato que `analisar()` devolveria."""

        checkpoint = self.checkpoint_existente(pasta)
        if checkpoint is None:
            raise FileNotFoundError("Nenhum checkpoint encontrado para esta pasta.")
        return checkpoint["grupos"]

    def descartar_checkpoint(self, pasta):
        """Remove o checkpoint salvo (usado quando o usuário escolhe
        explicitamente reanalisar do zero em vez de retomar)."""

        caminho = self._caminho_checkpoint(pasta)
        try:
            caminho.unlink(missing_ok=True)
        except OSError:
            pass

    def analisar(self, pasta, threshold):

        grupos_info = buscar_duplicatas(
            Path(pasta),
            threshold
        )

        resultado = []

        for grupo in grupos_info:

            imagens = []

            for info in grupo:

                imagens.append({

                    "arquivo": info.caminho.name,

                    "caminho": str(info.caminho),

                    "largura": info.largura,

                    "altura": info.altura,

                    "megapixels": info.megapixels,

                    "kb": info.tamanho_kb,

                    "acao": info.acao

                })

            resultado.append({

                "imagens": imagens

            })

        # Assim que a análise termina (a parte cara, de horas), salva
        # imediatamente o checkpoint — antes mesmo do usuário começar a
        # revisar. Isso garante que o resultado nunca se perde, independente
        # do que aconteça depois na tela (queda de luz, F5, fechar aba etc).
        self._salvar_checkpoint(pasta, threshold, resultado)

        return resultado

    def marcar_acao(self, pasta, caminho_imagem, nova_acao):
        """Atualiza a ação (manter/remover) de uma imagem no checkpoint
        salvo, replicando a mesma regra do frontend (ver função manter()
        em app.js): ao marcar uma imagem como 'manter', as demais do
        MESMO grupo voltam para 'remover'. Mantém o checkpoint sempre
        sincronizado com o que a tela mostra, a cada clique do usuário."""

        checkpoint = self.checkpoint_existente(pasta)
        if checkpoint is None:
            return False

        encontrado = False
        for grupo in checkpoint["grupos"]:
            caminhos_do_grupo = {img["caminho"] for img in grupo["imagens"]}
            if caminho_imagem not in caminhos_do_grupo:
                continue

            encontrado = True
            for imagem in grupo["imagens"]:
                if nova_acao == "manter":
                    imagem["acao"] = "manter" if imagem["caminho"] == caminho_imagem else "remover"
                else:
                    if imagem["caminho"] == caminho_imagem:
                        imagem["acao"] = nova_acao
            break

        if encontrado:
            self._salvar_checkpoint(pasta, checkpoint["threshold"], checkpoint["grupos"])

        return encontrado

    def remover_imagem_do_checkpoint(self, pasta, caminho_imagem):
        """Remove uma imagem do checkpoint salvo (chamado depois que o
        arquivo físico já foi movido para a lixeira), e remove o grupo
        inteiro se sobrar 1 imagem ou menos — mesma regra do frontend."""

        checkpoint = self.checkpoint_existente(pasta)
        if checkpoint is None:
            return False

        novos_grupos = []
        for grupo in checkpoint["grupos"]:
            grupo["imagens"] = [
                img for img in grupo["imagens"]
                if img["caminho"] != caminho_imagem
            ]
            if len(grupo["imagens"]) > 1:
                novos_grupos.append(grupo)

        self._salvar_checkpoint(pasta, checkpoint["threshold"], novos_grupos)

        return True