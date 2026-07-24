# Dashboard Meta Ads — Vitto

Aplicativo web em Streamlit para visualizar desempenho, filtros, alertas e
recomendações da conta Meta Ads `vitto01`.

## Recursos da tela inicial

- filtro por produto;
- filtro por status;
- filtro por objetivo;
- filtro por ação recomendada;
- filtro por faixa de custo;
- filtro de custo máximo por resultado;
- gráfico dos produtos com maior investimento;
- gráfico dos produtos com mais retorno;
- tabela dos anúncios em observação;
- indicação dos anúncios que precisam reduzir o custo por conversa;
- CPR atual, CPR alvo e percentual de redução necessário;
- recomendações práticas para cada anúncio;
- comparação entre orçamento atual e sugerido.

## Como o retorno é calculado

Enquanto vendas e faturamento não estiverem conectados, o painel considera:

`retorno = conversas iniciadas / gasto × R$ 100`

Ou seja, mostra quantas conversas cada produto gera a cada R$ 100 investidos.

Quando vendas forem integradas, o painel poderá usar CAC, ROAS, receita e lucro.

## Publicação no Streamlit Community Cloud

1. Crie um repositório no GitHub.
2. Envie todos os arquivos desta pasta.
3. No Streamlit Community Cloud, escolha **Create app**.
4. Selecione o repositório e o arquivo `streamlit_app.py`.
5. Clique em **Deploy**.
6. Mantenha o painel privado, pois contém dados financeiros.

## Ativar dados ao vivo da Meta

O MCP do ChatGPT não pode ser chamado diretamente pelo aplicativo web.
Para atualização ao vivo, use a Meta Marketing API.

Nas configurações privadas do Streamlit, adicione:

```toml
META_AD_ACCOUNT_ID = "1702365867809287"
META_ACCESS_TOKEN = "SEU_TOKEN_COM_PERMISSÃO_DE_LEITURA"
META_GRAPH_API_VERSION = "v25.0"
```

Nunca coloque o token no GitHub.

## Segurança

O aplicativo é somente leitura. Ele não pausa campanhas, não ativa anúncios
e não altera orçamento.
