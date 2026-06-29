from pathlib import Path

from buscar_duplicatas import buscar_duplicatas


class DuplicateService:

    def analisar(self, pasta, threshold):

        grupos = buscar_duplicatas(
            Path(pasta),
            threshold
        )

        resultado = []

        for grupo in grupos:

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

        return resultado