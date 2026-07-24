
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

st.set_page_config(
    page_title="Dashboard Meta Ads — Vitto",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

ACCOUNT_NAME = "vitto01"
SNAPSHOT_DATE = "24/07/2026"
TARGET_CPR = 6.00
BASE_DIR = Path(__file__).parent

st.markdown(
    """
    <style>
      .block-container {padding-top: 1.25rem; padding-bottom: 2rem;}
      [data-testid="stMetric"] {
        background: #ffffff;
        border: 1px solid #e2e8f0;
        border-radius: 14px;
        padding: 12px 16px;
        box-shadow: 0 2px 8px rgba(15, 23, 42, .06);
      }
      .critical-card {
        border-left: 6px solid #b91c1c;
        background: #fef2f2;
        padding: 15px 18px;
        border-radius: 9px;
        margin: 8px 0 18px 0;
      }
      .warning-card {
        border-left: 6px solid #d97706;
        background: #fffbeb;
        padding: 15px 18px;
        border-radius: 9px;
        margin: 8px 0 18px 0;
      }
      .success-card {
        border-left: 6px solid #15803d;
        background: #f0fdf4;
        padding: 15px 18px;
        border-radius: 9px;
        margin: 8px 0 18px 0;
      }
      .section-note {color:#64748b; font-size:.9rem;}
      .footer-note {color:#64748b; font-size:.84rem;}
    </style>
    """,
    unsafe_allow_html=True,
)


def brl(value: float | int) -> str:
    text = f"{float(value):,.2f}"
    return "R$ " + text.replace(",", "X").replace(".", ",").replace("X", ".")


def normalize_account_id(value: str) -> str:
    value = value.strip()
    return value[4:] if value.startswith("act_") else value


def infer_product(name: str) -> str:
    text = str(name or "").strip()
    low = text.lower()

    patterns = [
        (r"iphone\s*14\s*pro\s*max|14\s*pro\s*max", "iPhone 14 Pro Max"),
        (r"iphone\s*14\s*pro|14\s*pro", "iPhone 14 Pro"),
        (r"iphone\s*13\s*pro\s*max|13\s*pro\s*max", "iPhone 13 Pro Max"),
        (r"iphone\s*13\s*pro|13\s*pro", "iPhone 13 Pro"),
        (r"iphone\s*13|13\s*128", "iPhone 13"),
        (r"urban\s*fix", "Urban Fix"),
        (r"urban\s*multimarcas", "Urban Multimarcas"),
        (r"crescimento", "Campanha geral"),
    ]
    for pattern, product in patterns:
        if re.search(pattern, low):
            return product

    return text[:42] if text else "Produto não identificado"


def action_count(actions: Any) -> float:
    if not isinstance(actions, list):
        return 0.0

    preferred = [
        "onsite_conversion.messaging_conversation_started_7d",
        "onsite_conversion.messaging_conversation_started",
        "onsite_conversion.messaging_first_reply",
        "messaging_conversation_started_7d",
        "messaging_conversation_started",
    ]
    mapping = {
        str(item.get("action_type")): float(item.get("value", 0) or 0)
        for item in actions
        if isinstance(item, dict)
    }
    for action_type in preferred:
        if action_type in mapping:
            return mapping[action_type]
    return 0.0


@st.cache_data(ttl=900, show_spinner=False)
def fetch_meta_live(
    account_id: str,
    access_token: str,
    api_version: str,
    since: str,
    until: str,
) -> pd.DataFrame:
    account_id = normalize_account_id(account_id)
    base_url = f"https://graph.facebook.com/{api_version}"
    insights_url = f"{base_url}/act_{account_id}/insights"

    params = {
        "access_token": access_token,
        "level": "ad",
        "time_range": json.dumps({"since": since, "until": until}),
        "fields": ",".join([
            "campaign_id", "campaign_name",
            "adset_id", "adset_name",
            "ad_id", "ad_name",
            "spend", "impressions", "reach", "frequency",
            "clicks", "ctr", "cpc", "cpm", "actions",
        ]),
        "limit": 500,
    }

    all_rows: list[dict[str, Any]] = []
    url = insights_url
    while url:
        response = requests.get(
            url,
            params=params if url == insights_url else None,
            timeout=45,
        )
        response.raise_for_status()
        payload = response.json()
        all_rows.extend(payload.get("data", []))
        url = payload.get("paging", {}).get("next")
        params = {}

    if not all_rows:
        return pd.DataFrame()

    insights = pd.DataFrame(all_rows)
    for col in [
        "spend", "impressions", "reach", "frequency",
        "clicks", "ctr", "cpc", "cpm",
    ]:
        insights[col] = pd.to_numeric(
            insights.get(col, 0), errors="coerce"
        ).fillna(0)

    insights["results"] = insights.get(
        "actions", pd.Series([[]] * len(insights))
    ).apply(action_count)

    insights["cost_per_result"] = insights.apply(
        lambda row: (
            row["spend"] / row["results"]
            if row["results"] > 0 else 0
        ),
        axis=1,
    )
    insights["objective"] = "Conversas"
    insights["status"] = "ACTIVE"

    ads_url = f"{base_url}/act_{account_id}/ads"
    ads_params = {
        "access_token": access_token,
        "fields": (
            "id,name,status,effective_status,"
            "adset{id,name,daily_budget,campaign{id,name,daily_budget}}"
        ),
        "limit": 500,
    }

    ad_meta: dict[str, dict[str, Any]] = {}
    url = ads_url
    while url:
        response = requests.get(
            url,
            params=ads_params if url == ads_url else None,
            timeout=45,
        )
        response.raise_for_status()
        payload = response.json()

        for item in payload.get("data", []):
            adset = item.get("adset") or {}
            campaign = adset.get("campaign") or {}
            budget_cents = (
                campaign.get("daily_budget")
                or adset.get("daily_budget")
                or 0
            )
            ad_meta[str(item.get("id"))] = {
                "status": (
                    item.get("effective_status")
                    or item.get("status")
                    or "UNKNOWN"
                ),
                "daily_budget": float(budget_cents or 0) / 100,
            }

        url = payload.get("paging", {}).get("next")
        ads_params = {}

    insights["daily_budget"] = insights["ad_id"].astype(str).map(
        lambda item_id: ad_meta.get(item_id, {}).get("daily_budget", 0.0)
    )
    insights["status"] = insights["ad_id"].astype(str).map(
        lambda item_id: ad_meta.get(item_id, {}).get("status", "UNKNOWN")
    )
    return insights


def load_snapshot() -> pd.DataFrame:
    return pd.read_csv(
        BASE_DIR / "data_snapshot.csv",
        dtype={
            "campaign_id": str,
            "adset_id": str,
            "ad_id": str,
        },
    )


def classify_cost_band(row: pd.Series) -> str:
    if str(row.get("objective", "")).lower() != "conversas":
        return "Não comparável"

    cpr = float(row.get("cost_per_result", 0) or 0)
    if cpr <= TARGET_CPR:
        return "Saudável"
    if cpr <= 8:
        return "Aceitável"
    if cpr <= 10:
        return "Atenção"
    return "Crítico"


def add_recommendations(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()

    numeric_columns = [
        "daily_budget", "spend", "results", "cost_per_result",
        "impressions", "reach", "frequency", "clicks", "ctr", "cpc", "cpm",
    ]
    for col in numeric_columns:
        out[col] = pd.to_numeric(out.get(col, 0), errors="coerce").fillna(0)

    out["product"] = out["ad_name"].apply(infer_product)
    out["cost_band"] = out.apply(classify_cost_band, axis=1)
    out["return_per_100"] = out.apply(
        lambda row: (
            row["results"] / row["spend"] * 100
            if str(row["objective"]).lower() == "conversas"
            and row["spend"] > 0
            else 0
        ),
        axis=1,
    )
    out["target_cpr"] = out.apply(
        lambda row: (
            TARGET_CPR
            if str(row["objective"]).lower() == "conversas"
            else 0
        ),
        axis=1,
    )
    out["cpr_reduction_needed"] = (
        out["cost_per_result"] - out["target_cpr"]
    ).clip(lower=0)
    out["cpr_reduction_pct"] = out.apply(
        lambda row: (
            row["cpr_reduction_needed"] / row["cost_per_result"] * 100
            if row["cost_per_result"] > 0
            else 0
        ),
        axis=1,
    )

    def classify(row: pd.Series) -> tuple[str, float, str]:
        objective = str(row.get("objective", ""))
        cpr = float(row.get("cost_per_result", 0) or 0)
        spend = float(row.get("spend", 0) or 0)
        budget = float(row.get("daily_budget", 0) or 0)

        if objective.lower() == "alcance":
            return (
                "REVER / PAUSAR",
                0.0,
                "O objetivo é alcance, não conversas. Pausar se a prioridade for WhatsApp e vendas.",
            )

        if cpr >= 20 and spend >= 40:
            return (
                "PAUSAR URGENTE",
                0.0,
                "Pausar, revisar oferta e substituir o criativo antes de voltar a investir.",
            )

        if budget >= 25 and cpr >= TARGET_CPR:
            return (
                "REDUZIR ORÇAMENTO",
                max(15.0, round(budget * 0.50, 2)),
                "Reduzir orçamento até validar mais conversas e vendas com custo saudável.",
            )

        if cpr > 10:
            if spend >= max(28.0, budget * 2):
                return (
                    "PAUSAR / TROCAR CRIATIVO",
                    0.0,
                    "O custo permaneceu acima de R$ 10 após gasto relevante. Trocar criativo ou oferta.",
                )
            return (
                "OBSERVAR",
                budget,
                "Ainda há pouco volume. Definir limite de gasto; pausar se continuar acima de R$ 10.",
            )

        if 8 < cpr <= 10:
            return (
                "OBSERVAR",
                budget,
                "Manter temporariamente e revisar criativo, oferta e qualidade das conversas.",
            )

        if 0 < cpr <= TARGET_CPR and spend >= 50:
            suggested = round(budget * 1.15, 2) if budget > 0 else 0
            return (
                "AUMENTAR CONTROLADO",
                suggested,
                "Custo saudável e histórico suficiente para aumentar cerca de 15% e observar por 48 horas.",
            )

        return (
            "MANTER",
            budget,
            "Desempenho aceitável. Manter e analisar vendas, CAC e qualidade das conversas.",
        )

    classifications = out.apply(classify, axis=1)
    out["recommended_action"] = [item[0] for item in classifications]
    out["suggested_budget"] = [item[1] for item in classifications]
    out["recommendation_reason"] = [item[2] for item in classifications]
    return out


def aggregate_products(df: pd.DataFrame) -> pd.DataFrame:
    records = []
    for product, group in df.groupby("product", dropna=False):
        conversation_group = group[
            group["objective"].str.lower() == "conversas"
        ]
        spend = float(group["spend"].sum())
        conversation_spend = float(conversation_group["spend"].sum())
        results = float(conversation_group["results"].sum())
        records.append({
            "product": product,
            "spend": spend,
            "conversation_spend": conversation_spend,
            "results": results,
            "return_per_100": (
                results / conversation_spend * 100
                if conversation_spend > 0 else 0
            ),
            "weighted_cpr": (
                conversation_spend / results
                if results > 0 else 0
            ),
            "ads": len(group),
        })
    return pd.DataFrame(records)


# Fonte e período
st.sidebar.title("⚙️ Fonte de dados")
live_available = all(
    key in st.secrets
    for key in ["META_ACCESS_TOKEN", "META_AD_ACCOUNT_ID"]
)

mode_options = ["Snapshot atual"]
if live_available:
    mode_options.append("Meta ao vivo")

mode = st.sidebar.radio("Modo", mode_options)

period = st.sidebar.selectbox(
    "Período",
    ["Últimos 7 dias", "Últimos 14 dias", "Últimos 30 dias"],
    index=0,
)
days = {
    "Últimos 7 dias": 7,
    "Últimos 14 dias": 14,
    "Últimos 30 dias": 30,
}[period]

until = date.today()
since = until - timedelta(days=days - 1)

if mode == "Meta ao vivo":
    api_version = str(st.secrets.get("META_GRAPH_API_VERSION", "v25.0"))
    try:
        with st.spinner("Consultando a Meta Marketing API..."):
            df = fetch_meta_live(
                str(st.secrets["META_AD_ACCOUNT_ID"]),
                str(st.secrets["META_ACCESS_TOKEN"]),
                api_version,
                since.isoformat(),
                until.isoformat(),
            )
        source_label = (
            f"Meta ao vivo • {since.strftime('%d/%m/%Y')} "
            f"a {until.strftime('%d/%m/%Y')}"
        )
        if df.empty:
            st.warning(
                "A API não retornou dados para o período. "
                "Exibindo o snapshot."
            )
            df = load_snapshot()
            source_label = f"Snapshot • atualizado em {SNAPSHOT_DATE}"
    except Exception as exc:
        st.error(f"Não foi possível consultar a Meta: {exc}")
        st.info("Exibindo o snapshot salvo.")
        df = load_snapshot()
        source_label = f"Snapshot • atualizado em {SNAPSHOT_DATE}"
else:
    df = load_snapshot()
    source_label = f"Snapshot • atualizado em {SNAPSHOT_DATE}"

df = add_recommendations(df)

# Filtros
st.sidebar.divider()
st.sidebar.title("🔎 Filtros")

product_values = sorted(df["product"].dropna().astype(str).unique().tolist())
selected_products = st.sidebar.multiselect(
    "Produtos",
    product_values,
    default=product_values,
)

status_values = sorted(df["status"].dropna().astype(str).unique().tolist())
selected_status = st.sidebar.multiselect(
    "Status",
    status_values,
    default=status_values,
)

objective_values = sorted(
    df["objective"].dropna().astype(str).unique().tolist()
)
selected_objectives = st.sidebar.multiselect(
    "Objetivo",
    objective_values,
    default=objective_values,
)

actions_values = sorted(
    df["recommended_action"].dropna().astype(str).unique().tolist()
)
selected_actions = st.sidebar.multiselect(
    "Ação recomendada",
    actions_values,
    default=actions_values,
)

cost_band_values = [
    item for item in
    ["Saudável", "Aceitável", "Atenção", "Crítico", "Não comparável"]
    if item in df["cost_band"].unique()
]
selected_cost_bands = st.sidebar.multiselect(
    "Faixa de custo",
    cost_band_values,
    default=cost_band_values,
)

conversation_costs = df.loc[
    df["objective"].str.lower() == "conversas",
    "cost_per_result",
]
max_cpr_available = max(
    10.0,
    float(conversation_costs.max()) if not conversation_costs.empty else 10.0,
)
max_cpr_filter = st.sidebar.slider(
    "CPR máximo exibido",
    min_value=0.0,
    max_value=float(round(max_cpr_available + 2)),
    value=float(round(max_cpr_available + 2)),
    step=1.0,
)

filtered = df[
    df["product"].isin(selected_products)
    & df["status"].astype(str).isin(selected_status)
    & df["objective"].isin(selected_objectives)
    & df["recommended_action"].isin(selected_actions)
    & df["cost_band"].isin(selected_cost_bands)
].copy()

filtered = filtered[
    (filtered["objective"].str.lower() != "conversas")
    | (filtered["cost_per_result"] <= max_cpr_filter)
]

st.title("📊 Dashboard Meta Ads — Vitto")
st.caption(
    f"Conta {ACCOUNT_NAME} • {source_label} • "
    "Painel somente leitura: nenhuma campanha é alterada."
)

if filtered.empty:
    st.warning("Nenhum anúncio corresponde aos filtros selecionados.")
    st.stop()

conversation_df = filtered[
    filtered["objective"].str.lower() == "conversas"
].copy()
product_df = aggregate_products(filtered)

total_spend = float(filtered["spend"].sum())
total_results = float(conversation_df["results"].sum())
conversation_spend = float(conversation_df["spend"].sum())
weighted_cpr = (
    conversation_spend / total_results if total_results else 0
)
daily_budget = float(filtered["daily_budget"].sum())
observation_count = int(
    filtered["recommended_action"].isin([
        "OBSERVAR",
        "REVER / PAUSAR",
        "PAUSAR / TROCAR CRIATIVO",
        "PAUSAR URGENTE",
        "REDUZIR ORÇAMENTO",
    ]).sum()
)

c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Gasto", brl(total_spend))
c2.metric("Conversas", f"{total_results:,.0f}".replace(",", "."))
c3.metric("CPR médio", brl(weighted_cpr))
c4.metric("Orçamento diário", brl(daily_budget))
c5.metric("Produtos", f"{filtered['product'].nunique()}")
c6.metric("Em observação", f"{observation_count}")

# Alertas executivos
needs_reduction = conversation_df[
    conversation_df["cpr_reduction_needed"] > 0
].sort_values("cost_per_result", ascending=False)

if not needs_reduction.empty:
    top_reduction = needs_reduction.iloc[0]
    st.markdown(
        f"""
        <div class="critical-card">
          <b>Maior necessidade de redução de custo:</b>
          {top_reduction['ad_name']} está com CPR de
          <b>{brl(top_reduction['cost_per_result'])}</b>.
          Para alcançar o alvo de <b>{brl(TARGET_CPR)}</b>, precisa reduzir
          <b>{brl(top_reduction['cpr_reduction_needed'])}</b>
          ({top_reduction['cpr_reduction_pct']:.1f}%).
          <br><b>Ação indicada:</b>
          {top_reduction['recommendation_reason']}
        </div>
        """,
        unsafe_allow_html=True,
    )

winners = conversation_df[
    conversation_df["recommended_action"] == "AUMENTAR CONTROLADO"
].sort_values("cost_per_result")

if not winners.empty:
    winner = winners.iloc[0]
    st.markdown(
        f"""
        <div class="success-card">
          <b>Melhor oportunidade de escala:</b>
          {winner['ad_name']} — CPR de
          <b>{brl(winner['cost_per_result'])}</b> e
          {winner['return_per_100']:.1f} conversas por R$ 100.
          Orçamento sugerido:
          {brl(winner['daily_budget'])} →
          <b>{brl(winner['suggested_budget'])}</b>.
        </div>
        """,
        unsafe_allow_html=True,
    )

tabs = st.tabs([
    "Painel inicial",
    "Orçamentos",
    "Tabela completa",
    "Regras e recomendações",
])

with tabs[0]:
    st.subheader("Produtos com maior custo")
    st.markdown(
        '<div class="section-note">'
        "O gráfico soma o investimento dos anúncios associados a cada produto."
        "</div>",
        unsafe_allow_html=True,
    )

    left, right = st.columns(2)

    with left:
        cost_products = product_df.sort_values(
            "spend", ascending=True
        ).tail(8)
        fig_cost = px.bar(
            cost_products,
            x="spend",
            y="product",
            orientation="h",
            text_auto=".2f",
            labels={
                "spend": "Gasto (R$)",
                "product": "Produto",
            },
            title="Produtos com maior investimento",
        )
        fig_cost.update_layout(height=430, yaxis_title=None)
        st.plotly_chart(fig_cost, use_container_width=True)

    with right:
        return_products = product_df[
            product_df["results"] > 0
        ].sort_values("return_per_100", ascending=True).tail(8)

        fig_return = px.bar(
            return_products,
            x="return_per_100",
            y="product",
            orientation="h",
            text_auto=".1f",
            labels={
                "return_per_100": "Conversas por R$ 100",
                "product": "Produto",
            },
            title="Produtos com mais retorno",
        )
        fig_return.update_layout(height=430, yaxis_title=None)
        st.plotly_chart(fig_return, use_container_width=True)

    st.caption(
        "Retorno = conversas iniciadas por R$ 100 investidos. "
        "Quando vendas e faturamento forem conectados, esta métrica poderá "
        "ser substituída por CAC, ROAS e lucro."
    )

    st.divider()
    st.subheader("Anúncios em observação")

    observation = filtered[
        filtered["recommended_action"].isin([
            "OBSERVAR",
            "REVER / PAUSAR",
            "PAUSAR / TROCAR CRIATIVO",
            "PAUSAR URGENTE",
            "REDUZIR ORÇAMENTO",
        ])
    ].sort_values(
        ["cost_per_result", "spend"],
        ascending=[False, False],
    )

    observation_cols = [
        "product",
        "ad_name",
        "spend",
        "cost_per_result",
        "ctr",
        "cost_band",
        "recommended_action",
        "recommendation_reason",
    ]
    observation_table = observation[observation_cols].rename(columns={
        "product": "Produto",
        "ad_name": "Anúncio",
        "spend": "Gasto",
        "cost_per_result": "CPR atual",
        "ctr": "CTR (%)",
        "cost_band": "Faixa",
        "recommended_action": "Ação",
        "recommendation_reason": "Recomendação",
    })

    st.dataframe(
        observation_table,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Gasto": st.column_config.NumberColumn(format="R$ %.2f"),
            "CPR atual": st.column_config.NumberColumn(format="R$ %.2f"),
            "CTR (%)": st.column_config.NumberColumn(format="%.2f%%"),
        },
    )

    st.divider()
    st.subheader("Anúncios que precisam reduzir o custo por conversa")

    reduction_table = needs_reduction[[
        "product",
        "ad_name",
        "spend",
        "cost_per_result",
        "target_cpr",
        "cpr_reduction_needed",
        "cpr_reduction_pct",
        "recommended_action",
        "recommendation_reason",
    ]].rename(columns={
        "product": "Produto",
        "ad_name": "Anúncio",
        "spend": "Gasto",
        "cost_per_result": "CPR atual",
        "target_cpr": "CPR alvo",
        "cpr_reduction_needed": "Redução necessária",
        "cpr_reduction_pct": "Redução necessária (%)",
        "recommended_action": "Ação",
        "recommendation_reason": "Como agir",
    })

    st.dataframe(
        reduction_table,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Gasto": st.column_config.NumberColumn(format="R$ %.2f"),
            "CPR atual": st.column_config.NumberColumn(format="R$ %.2f"),
            "CPR alvo": st.column_config.NumberColumn(format="R$ %.2f"),
            "Redução necessária": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
            "Redução necessária (%)": st.column_config.NumberColumn(
                format="%.1f%%"
            ),
        },
    )

    st.divider()
    st.subheader("Recomendações rápidas")

    quick = filtered[[
        "product",
        "ad_name",
        "recommended_action",
        "daily_budget",
        "suggested_budget",
        "recommendation_reason",
    ]].sort_values(
        "recommended_action"
    ).rename(columns={
        "product": "Produto",
        "ad_name": "Anúncio",
        "recommended_action": "Decisão",
        "daily_budget": "Orçamento atual",
        "suggested_budget": "Orçamento sugerido",
        "recommendation_reason": "Próximo passo",
    })

    st.dataframe(
        quick,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Orçamento atual": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
            "Orçamento sugerido": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
        },
    )

with tabs[1]:
    budget_df = filtered[[
        "product",
        "ad_name",
        "daily_budget",
        "suggested_budget",
        "recommended_action",
    ]].sort_values("daily_budget", ascending=False)

    budget_long = budget_df.melt(
        id_vars=["product", "ad_name", "recommended_action"],
        value_vars=["daily_budget", "suggested_budget"],
        var_name="tipo",
        value_name="valor",
    )
    budget_long["tipo"] = budget_long["tipo"].map({
        "daily_budget": "Atual",
        "suggested_budget": "Sugerido",
    })

    fig_budget = px.bar(
        budget_long,
        x="ad_name",
        y="valor",
        color="tipo",
        barmode="group",
        labels={
            "ad_name": "Anúncio",
            "valor": "Orçamento diário (R$)",
            "tipo": "",
        },
        title="Orçamento diário atual x sugerido",
    )
    fig_budget.update_layout(height=500, xaxis_tickangle=-30)
    st.plotly_chart(fig_budget, use_container_width=True)

    st.dataframe(
        budget_df.rename(columns={
            "product": "Produto",
            "ad_name": "Anúncio",
            "daily_budget": "Orçamento atual",
            "suggested_budget": "Orçamento sugerido",
            "recommended_action": "Ação",
        }),
        use_container_width=True,
        hide_index=True,
        column_config={
            "Orçamento atual": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
            "Orçamento sugerido": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
        },
    )

with tabs[2]:
    display_cols = [
        "product",
        "campaign_name",
        "adset_name",
        "ad_name",
        "status",
        "objective",
        "daily_budget",
        "spend",
        "results",
        "cost_per_result",
        "target_cpr",
        "cpr_reduction_needed",
        "return_per_100",
        "impressions",
        "reach",
        "frequency",
        "clicks",
        "ctr",
        "cpc",
        "cpm",
        "cost_band",
        "recommended_action",
        "suggested_budget",
        "recommendation_reason",
        "campaign_id",
        "adset_id",
        "ad_id",
    ]

    table = filtered[display_cols].rename(columns={
        "product": "Produto",
        "campaign_name": "Campanha",
        "adset_name": "Conjunto",
        "ad_name": "Anúncio",
        "status": "Status",
        "objective": "Objetivo",
        "daily_budget": "Orçamento diário",
        "spend": "Gasto",
        "results": "Resultados",
        "cost_per_result": "Custo por resultado",
        "target_cpr": "CPR alvo",
        "cpr_reduction_needed": "Redução necessária",
        "return_per_100": "Conversas por R$ 100",
        "impressions": "Impressões",
        "reach": "Alcance",
        "frequency": "Frequência",
        "clicks": "Cliques",
        "ctr": "CTR (%)",
        "cpc": "CPC",
        "cpm": "CPM",
        "cost_band": "Faixa de custo",
        "recommended_action": "Ação recomendada",
        "suggested_budget": "Orçamento sugerido",
        "recommendation_reason": "Justificativa",
        "campaign_id": "ID Campanha",
        "adset_id": "ID Conjunto",
        "ad_id": "ID Anúncio",
    })

    st.dataframe(
        table,
        use_container_width=True,
        hide_index=True,
        height=620,
        column_config={
            "Orçamento diário": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
            "Gasto": st.column_config.NumberColumn(format="R$ %.2f"),
            "Custo por resultado": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
            "CPR alvo": st.column_config.NumberColumn(format="R$ %.2f"),
            "Redução necessária": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
            "Conversas por R$ 100": st.column_config.NumberColumn(
                format="%.1f"
            ),
            "CPC": st.column_config.NumberColumn(format="R$ %.2f"),
            "CPM": st.column_config.NumberColumn(format="R$ %.2f"),
            "Orçamento sugerido": st.column_config.NumberColumn(
                format="R$ %.2f"
            ),
            "CTR (%)": st.column_config.NumberColumn(format="%.2f%%"),
        },
    )

    st.download_button(
        "Baixar dados filtrados em CSV",
        data=table.to_csv(index=False).encode("utf-8-sig"),
        file_name="meta_ads_vitto_filtrado.csv",
        mime="text/csv",
    )

with tabs[3]:
    st.subheader("Faixas de custo por conversa")
    rules = pd.DataFrame([
        ["Saudável", "Até R$ 6", "Pode escalar se houver volume, vendas e qualidade."],
        ["Aceitável", "R$ 6 a R$ 8", "Manter e acompanhar vendas/CAC."],
        ["Atenção", "R$ 8 a R$ 10", "Revisar criativo e definir limite de gasto."],
        ["Crítico", "Acima de R$ 10", "Pausar ou trocar criativo após gasto suficiente."],
    ], columns=["Faixa", "CPR", "Decisão"])
    st.dataframe(rules, use_container_width=True, hide_index=True)

    st.subheader("Recomendações atuais da Meta")
    recs = pd.DataFrame([
        ["Opportunity Score", "82/100"],
        ["Clique para mensagem", "Possível redução de 7% no custo por conversa"],
        ["Vídeos 9:16 com áudio", "Possível redução de 8% no custo por resultado"],
        ["Música", "Possível redução de 7% no custo por conversa"],
        ["Melhorias de texto Advantage+", "Possível redução de 10% no custo por resultado"],
    ], columns=["Item", "Indicação"])
    st.dataframe(recs, use_container_width=True, hide_index=True)

    st.info(
        "Reduzir orçamento não garante redução do custo por conversa. "
        "Quando o CPR está alto, as ações principais são revisar oferta, "
        "criativo, preço, segmentação, posicionamentos e atendimento no WhatsApp."
    )

st.divider()
st.markdown(
    """
    <div class="footer-note">
      O painel é somente leitura. Tokens devem ficar apenas nas configurações
      privadas da hospedagem. Nunca inclua credenciais no GitHub.
    </div>
    """,
    unsafe_allow_html=True,
)
