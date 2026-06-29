# Image Duplicate Manager

Ferramenta para encontrar imagens visualmente duplicadas/similares dentro de uma pasta (recursivamente), usando embeddings CLIP para comparar o conteúdo visual — não apenas hash de arquivo. Detecta cópias, redimensionamentos e fotos quase idênticas, e ajuda a decidir qual manter em cada grupo (com base em resolução e tamanho de arquivo).

Tem duas formas de uso:

- **Interface web** (`web_app.py`) — recomendada para revisão manual grupo a grupo, com miniaturas, navegação e remoção com um clique.
- **CLI standalone** (`buscar_duplicatas.py`) — para gerar um relatório em Excel e revisar/aplicar exclusões em lote.

---

## Por que CLIP e não hash de arquivo?

Hashes (MD5, perceptual hash, etc.) só detectam cópias exatas ou quase exatas bit a bit. O CLIP compara o **conteúdo visual** da imagem, então também encontra:

- A mesma foto exportada em resoluções/qualidades diferentes
- Recortes/crops levemente diferentes da mesma cena
- Imagens muito parecidas (ex: sequência de fotos do mesmo momento)

O `threshold` (0.80–0.99) controla o quão parecidas as imagens precisam ser para contar como duplicata — veja a seção [Threshold](#threshold) abaixo.

---

## Estrutura do projeto

```
.
├── web_app.py              # Servidor Flask (ponto de entrada da interface web)
├── api.py                  # Rotas da API (Blueprint Flask)
├── services/
│   └── duplicate_service.py    # Camada de serviço: análise + checkpoint em disco
├── buscar_duplicatas.py    # Motor de busca (CLIP) + CLI standalone + cache de embeddings
├── templates/
│   └── dashboard.html      # Interface web
├── static/
│   ├── js/app.js           # Lógica do frontend
│   └── css/style.css       # Estilos
└── README.md
```

> `api.py` importa de `services.duplicate_service` — garanta que existe um `services/__init__.py` (mesmo vazio) para o Python reconhecer a pasta como pacote.

---

## Instalação

Requer **Python 3.11+** (usa sintaxe de type hints moderna, ex: `list[InfoImagem]`).

```bash
pip install flask pillow openpyxl open_clip_torch
```

### GPU (recomendado)

Com milhares de imagens, CPU pode levar horas. Com GPU NVIDIA (CUDA), a mesma análise costuma cair para minutos. Instale o PyTorch com suporte a CUDA (troque `cu121` pela versão correspondente à sua GPU — veja a versão exata em [pytorch.org/get-started/locally](https://pytorch.org/get-started/locally/)):

```bash
pip uninstall torch
pip install torch --index-url https://download.pytorch.org/whl/cu121
```

Sem GPU, a instalação padrão do PyTorch já funciona (só mais lenta). O script detecta sozinho se há CUDA disponível e avisa no console qual dispositivo está usando.

---

## Uso — Interface web

```bash
python web_app.py
```

Abre em `http://127.0.0.1:5000`. Fluxo:

1. Clique no ícone de pasta (📁) para escolher a pasta a analisar (abre o seletor nativo do sistema).
2. Ajuste o **threshold** se quiser (padrão `0.92`).
3. Clique em **Iniciar análise**.
4. Revise grupo por grupo: a imagem marcada como **MELHOR** é a sugestão automática (maior resolução; tamanho de arquivo como critério de desempate). Use **✔ Manter** para trocar a sugestão, ou **🗑 Remover** para mover qualquer imagem do grupo para a lixeira.
5. Use **◀ Anterior** / **Próximo ▶** (ou as setas do teclado) para navegar entre grupos.

### Onde vão as imagens removidas

Ao remover, a imagem **não é apagada** — é movida para uma pasta `.lixeira`, criada na **raiz da pasta selecionada na análise** (não na subpasta onde a imagem estava, mesmo em buscas recursivas). Isso mantém todas as remoções centralizadas num único lugar, fácil de revisar ou restaurar manualmente.

Há um botão **↩ Desfazer última remoção**, que move o último arquivo removido de volta à posição original. Funciona como uma pilha (undo), mas só para a sessão atual do servidor — reiniciar o `web_app.py` limpa esse histórico.

### Retomando uma análise interrompida

Sempre que uma análise termina, o resultado é salvo automaticamente num arquivo `.checkpoint_analise.json`, também na raiz da pasta analisada. Ele guarda os grupos encontrados **e** as decisões de manter/remover já feitas durante a revisão.

Se você fechar o navegador, reiniciar o servidor, ou tiver uma queda de energia no meio da revisão, ao clicar em **Iniciar análise** na mesma pasta, a aplicação detecta o checkpoint e oferece duas opções:

- **OK** → retoma a análise salva (carrega instantaneamente, sem reprocessar nada)
- **Cancelar** → ignora o checkpoint e roda uma análise nova do zero

### Cache de embeddings (a parte mais lenta)

A etapa mais demorada da análise é calcular o embedding CLIP de cada imagem. Para evitar recalcular isso do zero a cada execução, é mantido um arquivo `.cache_embeddings.pkl` na raiz da pasta, indexado por caminho + data de modificação + tamanho do arquivo.

Na prática:

- Imagens que **não mudaram** desde a última análise são reaproveitadas do cache (não passam pelo CLIP de novo).
- Apenas imagens **novas ou modificadas** são processadas.
- O cache é salvo periodicamente durante o processamento (a cada ~200 imagens novas), não só ao final — então mesmo uma interrupção no meio do cálculo preserva o progresso até aquele ponto.

Isso significa que rodar a análise duas vezes na mesma pasta (mesmo sem checkpoint de revisão) é muito mais rápido da segunda vez em diante.

### Arquivos ocultos gerados na pasta analisada

| Arquivo/pasta | Conteúdo | Pode apagar? |
|---|---|---|
| `.lixeira/` | Imagens removidas durante a revisão | Sim, mas perde o histórico de undo |
| `.checkpoint_analise.json` | Grupos da última análise + progresso de revisão | Sim, força uma análise nova na próxima vez |
| `.cache_embeddings.pkl` | Embeddings CLIP já calculados | Sim, mas a próxima análise recalcula tudo do zero |

Todos esses três nomes são automaticamente ignorados ao escanear a pasta em busca de imagens (não entram na análise como se fossem fotos).

---

## Uso — CLI standalone (`buscar_duplicatas.py`)

Útil para gerar um relatório em Excel com miniaturas, revisar offline, e aplicar a exclusão em lote depois.

### Modo interativo (recomendado)

```bash
python buscar_duplicatas.py
```

Abre um menu numerado:

```
1. Buscar duplicatas e gerar relatório Excel
2. Aplicar exclusão a partir de um Excel já revisado
3. Sair
```

### Modo direto (linha de comando)

```bash
# gera duplicatas.xlsx
python buscar_duplicatas.py "C:/Users/voce/Pictures" --threshold 0.92

# nome customizado para o Excel
python buscar_duplicatas.py "C:/Users/voce/Pictures" --threshold 0.92 --excel relatorio.xlsx

# aplica as exclusões marcadas como "remover" no Excel revisado
python buscar_duplicatas.py --aplicar-exclusao relatorio.xlsx

# idem, sem pedir confirmação no terminal (use com cautela)
python buscar_duplicatas.py --aplicar-exclusao relatorio.xlsx --sem-confirmacao
```

### Fluxo recomendado

1. Rode a análise (opção 1 do menu, ou modo direto) — gera um `.xlsx` com uma linha por imagem, miniatura embutida, métricas (resolução, megapixels, tamanho) e uma coluna **Ação** já preenchida (`MELHOR` ou `remover`).
2. Abra o Excel e ajuste a coluna **Ação** manualmente onde quiser discordar da sugestão automática (ex: trocar `remover` por `manter` numa linha específica).
3. Rode a opção 2 do menu (ou `--aplicar-exclusao`) apontando para o Excel revisado — o script apaga **permanentemente** (sem lixeira) só as linhas marcadas como `remover`, pedindo confirmação explícita antes.

> O CLI standalone também se beneficia do cache de embeddings (`.cache_embeddings.pkl`) descrito acima — reanalisar a mesma pasta é bem mais rápido na segunda vez.

---

## Threshold

Controla o quão parecidas duas imagens precisam ser (similaridade de cosseno entre embeddings CLIP, de 0 a 1) para serem agrupadas como duplicatas:

| Faixa | Uso |
|---|---|
| `0.98–0.99` | Só cópias exatas ou redimensionamentos diretos |
| `0.92–0.97` | Duplicatas com pequenas diferenças (padrão: `0.92`) |
| `0.85–0.91` | Imagens muito parecidas, mesma cena/sessão de fotos |

Thresholds mais baixos pegam mais candidatas, mas aumentam o risco de falsos positivos (fotos parecidas mas não duplicadas).

---

## Como funciona, por baixo dos panos

1. **Varredura**: percorre a pasta recursivamente, ignorando `.lixeira`, `.git`, `__pycache__` e os arquivos de cache/checkpoint.
2. **Embeddings**: cada imagem passa pelo modelo CLIP (`ViT-B-32`, pesos `laion2b_s34b_b79k`), gerando um vetor normalizado que representa seu conteúdo visual. Em GPU, usa precisão `fp16` para acelerar e economizar VRAM.
3. **Comparação em blocos**: em vez de comparar todas as imagens contra todas de uma vez (o que explodiria a memória com muitas imagens), a similaridade é calculada em blocos (chunks) de 512 linhas por vez.
4. **Agrupamento (Union-Find)**: pares com similaridade acima do threshold são unidos em grupos usando uma estrutura union-find, em O(N) amortizado.
5. **Metadados de qualidade**: para cada imagem de cada grupo, lê resolução e tamanho do arquivo; ordena por resolução (desempate por tamanho) e marca a primeira como `manter`, as demais como `remover`.

---

## Dependências

```
flask
pillow
openpyxl
open_clip_torch
torch          # CPU por padrão; veja a seção GPU acima para CUDA
```

A interface web também usa `tkinter` (para o seletor nativo de pastas), que normalmente já vem com a instalação padrão do Python no Windows.

---

## Limitações conhecidas

- O `.checkpoint_analise.json` e o `.cache_embeddings.pkl` são por pasta, não por usuário — se duas pessoas analisarem a mesma pasta compartilhada ao mesmo tempo, podem sobrescrever o checkpoint uma da outra.
- **Desfazer** (`/api/desfazer`) restaura o arquivo físico de volta à pasta original, mas não reconstrói a posição exata da imagem dentro do checkpoint salvo — ela pode não reaparecer no grupo certo se você recarregar a página depois de um desfazer.
- A interface web roda com o servidor de desenvolvimento do Flask (`debug=True`), adequado para uso local/pessoal — não é recomendado expor isso publicamente sem antes trocar por um servidor WSGI de produção.