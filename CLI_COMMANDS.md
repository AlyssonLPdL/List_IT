# Comandos do CLI

Este arquivo reúne os comandos suportados pelo `cli.py` para usar a aplicação.

---

## Comandos gerais (antes de abrir uma lista)

- `show_lists`
  - Lista todas as listas disponíveis no banco **principal**.

- `show_wait_lists`
  - Lista todas as listas disponíveis no banco de **espera**.

- `create_list <nome>`
  - Cria uma nova lista no banco **principal** com o nome fornecido.
  - Exemplo: `create_list Animes 2025`

- `create_wait_list <nome>`
  - Cria uma nova lista no banco de **espera** com o nome fornecido.
  - Exemplo: `create_wait_list Animes 2025 (offline)`

- `open <id|nome>`
  - Abre uma lista do banco **principal** para navegação usando o `id` ou o nome exato.
  - Exemplo: `open 1` ou `open Minha Lista`

- `open_wait <id|nome>`
  - Abre uma lista do banco de **espera** para navegação usando o `id` ou o nome exato.
  - Exemplo: `open_wait 1` ou `open_wait Minha Lista (offline)`

- `delete_list <id|nome>`
  - Deleta uma lista do banco **principal**. Será solicitada confirmação antes da exclusão.
  - Exemplo: `delete_list 3` ou `delete_list Minha Lista`

- `delete_wait_list <id|nome>`
  - Deleta uma lista do banco de **espera** (com confirmação).

- `migrate_all_wait [id] [--dry-run]`
  - Migra de uma vez todas as listas de espera (ou só a do `id`) para o principal, criando no principal as listas que não existirem.
  - Com `--dry-run`, só simula e mostra o que migraria, sem alterar nada.

- `verify_api`
  - Verifica se a API do AniList está respondendo corretamente (útil para saber se dá para migrar ou buscar dados).

- `migrate_wait <id>`
  - Inicia o processo interativo de migração seletiva a partir da lista de espera com o ID informado.
  - Exibe as linhas da lista, permitindo escolher quais migrar (IDs separados por vírgula).
  - Depois, lista as listas principais disponíveis e pergunta para qual migrar.
  - Os itens migrados são marcados como `migrated=1` no banco de espera e não são excluídos.

- `clear_wait`
  - **Limpa** todo o banco de espera (remove todas as listas e linhas). Solicita confirmação antes de executar.

- `clear` ou `cls`
  - Limpa a tela do terminal.

- `help` ou `?`
  - Mostra os comandos disponíveis no contexto atual.

- `exit` ou `quit`
  - Sai do CLI.

- `show_sequences` / `create_sequence <nome>` / `open_sequence <id|nome>` / `delete_sequence <id|nome>`
  - Sequências do banco principal: listar (com total de itens), criar (pergunta a descrição), ver os itens na ordem e apagar a sequência (os itens continuam nas listas).

- `sequence_add <seq_id> <item_id,item_id,...>` / `sequence_remove <seq_id> <item_id,...>`
  - Adiciona/remove itens do principal numa sequência pelos IDs.

- `sequence_order <seq_id> <item_id,item_id,...>`
  - Define a ordem completa da sequência. Precisa incluir **todos** os itens dela, sem extras.

- `admin_stats`
  - Estatísticas do Admin: total de itens/listas/sequências, sem imagem, sem sinopse, sem sequência e contagens por tipo/status/opinião.

- `duplicates`
  - Acha possíveis duplicados (mesma normalização do Admin, ignorando numeral romano solto), sugere excluir os excedentes mantendo o 1º de cada grupo e exclui as posições que você confirmar.

- `export_json [arquivo.json]`
  - Exporta **todos** os itens do principal em JSON (mesmo formato do export do Admin).

- `refresh_images` / `refresh_details`
  - Busca de novo, para o banco principal inteiro, capa de quem está sem/placeholder e sinopse/sinônimos de quem está faltando. Pede confirmação e pode demorar.

- `move`
  - Inicia o processo interativo para mover itens entre listas do banco **principal**.
  - Primeiro, lista todas as listas principais e pede para escolher a **origem**.
  - Em seguida, exibe os itens da lista origem com seus IDs e pergunta quais mover (IDs separados por vírgula).
  - Depois, lista as outras listas principais (excluindo a origem) e pergunta a **destino**.
  - Confirma a operação e executa a movimentação.
  - Os itens são atualizados para a nova lista e permanecem com todos os dados (nome, tags, sinopse, etc.).

---

## Comandos dentro de um contexto de lista aberta

Ao abrir uma lista (seja ela do banco principal ou de espera), você pode usar estes comandos para navegar e gerenciar os itens:

- `create_line <nome>`
  - Inicia o **assistente interativo** para criar uma nova linha na lista atual (banco principal).
  - O assistente pergunta, passo a passo:
    1. Tags (números da tabela ou nomes separados por vírgula, inclusive tag personalizada).
    2. Tipo de mídia (Anime, Filme, Manga, Manhwa, Webtoon, Novel).
    3. Status (Vendo/Lendo, Concluido, Assistir/Ler, Cancelado, Dropado, Conheço — os mesmos valores do web).
    4. Episódio/Capítulo atual.
    5. Opinião (de Favorito a Não Vi).
    6. Alias/apelido (opcional).
  - A tela é limpa a cada etapa para facilitar a leitura.
  - Exemplo: `create_line Sakamoto Days`

- `create_wait_line <nome>`
  - Mesmo funcionamento do `create_line`, mas preserva o comportamento de criar na lista atual.
  - Use `create_line` para o mesmo efeito; esse comando não precisa alterar o banco alvo.
  - Exemplo: `create_wait_line One Piece`

- `show_lines` [filtro]
  - Exibe as linhas da lista. Se passar um filtro, aplica busca avançada.
  - Exemplo: `show_lines +anime +Favorito -ruim`

- `show_tags`
  - Mostra todas as tags disponíveis na lista.

- `highlights` (ou `show_highlights`)
  - Itens pendentes de verificação da lista (Vendo/Lendo sem check há 20+ dias, igual ao web).
  - `verify_highlights <posições>` marca as posições da exibição de highlights como verificadas; `verify_highlights all` marca todas.

- `show_missing` (ou `faltantes`)
  - Itens sem capa, sem sinopse ou com menos de 3 sinônimos, mostrando o que falta em cada um.
  - `fix_missing` busca na AniList e preenche o que falta de todos eles (em massa, igual ao Admin).

- `stats`
  - Contagens da lista aberta: total, tipo, status, opinião, classes especiais e faltantes.

- `bulk`
  - Ação em massa do Admin sobre a exibição atual (ou a lista toda): adicionar/remover/definir tags, status, opinião, tipo, episódio (definir/incrementar), mover de lista, adicionar/remover de sequência, atualizar capa/sinopse/sinônimos e excluir. Você escolhe as posições (ou `all`), a operação e confirma.

- `toggle_censure`
  - Liga/desliga esconder itens com a tag **Hentai** nas exibições (igual ao toggle do web; no CLI começa desligado).

- `show_classe <classe>`
  - Filtra pela classe especial do web: `BestLove`, `Love`, `Goat`, `Putaria`, `Pika`, `Cancelado`.
  - Exemplo: `show_classe Love`

- `test_api_img <nome>`
  - Busca imagens na API AniList para o título informado.
  - Pergunta se é Anime ou Manga.
  - Exibe até 5 URLs de capas encontradas (se houver).
  - Útil para verificar se a API tem imagens antes de criar uma linha.
  - Exemplo: `test_api_img Naruto`

- `search_<termo>`
  - Busca itens pelo nome, alias ou sinônimos dentro da lista aberta (igual à busca do web).
  - Exemplo: `search_Naruto`

- `open_<nome>`
  - Abre diretamente um item da lista pelo nome.
  - Funciona para correspondências exatas e tentará correspondências parciais se houver apenas um resultado.
  - Exemplo: `open_Naruto`

- `show_<tag>`
  - Exibe itens que possuem a tag indicada.
  - Exemplo: `show_romance`

- `show_anime`, `show_filme`, `show_manga`, `show_manhwa`, `show_webtoon`, `show_novel`
  - Filtra itens pelo tipo de conteúdo.

- `show_<status>`
  - Filtra itens por status: `show_vendo`, `show_lendo`, `show_assistir`, `show_ler`, `show_concluido`, `show_cancelado`, `show_dropado`, `show_conheco` (os nomes em inglês antigos, como `show_seeing`, continuam valendo).

- `show_<opiniao>`
  - Filtra itens por opinião, como `show_favorito`, `show_muito_bom`, `show_recomendo`, etc.

- `sort_0-9`
  - Ordena itens por ID crescente.

- `sort_9-0`
  - Ordena itens por ID decrescente.

- `sort_a-z`
  - Ordena itens por nome em ordem alfabética crescente.

- `sort_z-a`
  - Ordena itens por nome em ordem alfabética decrescente.

- `sort_rate`
  - Ordena itens pela prioridade de opinião (Favorito > Muito Bom > ... > Não Vi).

- `sort_rate -r`
  - Ordena itens pela prioridade de opinião em ordem reversa.

- `sort_ep` / `sort_ep-desc`
  - Ordena por episódio/capítulo crescente/decrescente (igual aos botões de ordem do web).

- `next` / `prev`
  - Navega pelas páginas na exibição atual.

- `<número>`
  - Vai diretamente para a página indicada na exibição atual.

- `export_list` [nome_arquivo]
  - Exporta a exibição corrente para um arquivo `.xlsx`.
  - Pergunta quais colunas incluir e gera uma linha por tag.
  - Exemplo: `export_list minha_lista.xlsx`

- `export_json` [nome_arquivo]
  - Exporta a exibição corrente em JSON (mesmo formato do export de selecionados do Admin).

- Sequências/Admin também funcionam de dentro da lista: `show_sequences`, `open_sequence`, `admin_stats`, `duplicates`, etc.

- `back` ou `b`
  - Volta para o menu principal.

---

## Comandos dentro de um item aberto

Quando você abre um item específico (usando `open_<nome>` ou `open_<número>`), os comandos abaixo estão disponíveis:

- `next` / `n`
  - Abre o próximo item na exibição atual.

- `prev` / `p`
  - Abre o item anterior na exibição atual.

- `show_details`
  - Mostra os detalhes completos do item (ID, nome, sinopse, sinônimos, imagem, etc.).

- `edit <campo> <novo_valor>`
  - Edita um campo específico do item localmente (grava com `save`).
  - Campos suportados: `nome`, `alias`, `conteudo`, `status`, `episodio`, `opiniao`, `tags`, `sinopse`, `imagem_url`, `sinonimos`.
  - `edit <campo> -` limpa o campo (alias/episódio viram vazio; no principal, capa e sinopse vazias não apagam o que já está salvo, igual ao web).
  - Exemplo: `edit tags romance,aventura`

- `edit`
  - Entra em modo de edição interativo, onde você pode alterar vários campos um por um.

- `save`
  - Salva as alterações no servidor, respeitando o banco de onde o item veio: na espera vai tudo numa chamada; no principal salva núcleo, detalhes (sinopse/sinônimos) e capa nas rotas próprias de cada um.

- `refresh`
  - Recarrega os dados do item do servidor (pela lista), descartando alterações locais não salvas.

- `delete`
  - Exclui o item permanentemente do banco certo (principal ou espera), com confirmação.

- `check`
  - Atualiza a data/hora do "highlight" deste item (só no principal).

- `show_sequences` / `sequence_add` / `sequence_remove`
  - Mostra as sequências do item e adiciona/remove ele de uma sequência escolhida na lista numerada.

- `fix_media`
  - Busca capa, sinopse e sinônimos que estiverem faltando (igual ao "corrigir" automático do web; não sobrescreve o que já está bom).

- `search_image`
  - Busca capas na AniList pelo nome do item, lista as URLs e aplica a escolhida (ou uma URL colada por você).

- `translate_sinopse`
  - Traduz a sinopse para português e, se você confirmar, substitui e salva.

- `back` ou `b`
  - Volta para a lista aberta (contexto anterior).

- `clear` ou `cls`
  - Limpa a tela.

- `exit` ou `quit`
  - Sai do CLI.

---

## Notas úteis

- O servidor Flask deve estar rodando em `http://localhost:5000` para que o CLI funcione.
- Se o servidor estiver com senha (`LIST_IT_PASSWORD`), defina a mesma variável (e `LIST_IT_USERNAME`, se mudou) no ambiente do CLI: ele autentica igual ao web. A senha nunca é enviada para a AniList.
- Caso use outra porta ou host, configure a variável de ambiente `API_BASE` antes de rodar o CLI:
  - **Windows (PowerShell)**:
    ```powershell
    $env:API_BASE = "http://localhost:5000"
    python cli.py