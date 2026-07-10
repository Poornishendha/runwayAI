import streamlit as st
from langgraph.types import Command
from app.persona import Persona


def render_monitoring_panel(state: dict, graph, config: dict):
    st.subheader("Phase 6 — Live Monitoring")

    app_endpoint = state.get("app_endpoint", "")
    if app_endpoint:
        st.caption(f"Live endpoint: [{app_endpoint}]({app_endpoint})")

    persona = state.get("persona", "vibecoder")
    metrics = state.get("metrics_snapshot") or {}
    recs = state.get("recommendations") or []
    total_cost = state.get("total_ai_cost_usd", 0.0)
    budget = state.get("daily_ai_budget_usd", 10.0)

    tab_app, tab_infra, tab_cost, tab_recs = st.tabs(
        ["App Metrics", "Infra Metrics", "AI Costs", "Recommendations"]
    )

    with tab_app:
        col1, col2, col3 = st.columns(3)
        col1.metric("p95 Latency (ms)", metrics.get("app_latency_p95_ms", "—"))
        col2.metric("Cache Hit Rate", f"{metrics.get('cache_hit_rate', 0):.0%}" if metrics else "—")
        col3.metric("Active Sessions", metrics.get("active_sessions", "—"))

        if "request_volume_history" in metrics:
            st.line_chart(metrics["request_volume_history"])

        anomalies = state.get("anomalies") or []
        for a in anomalies:
            level = a.get("level", "warning")
            msg = a.get("message", "")
            if level == "error":
                st.error(msg)
            else:
                st.warning(msg)

    with tab_infra:
        col1, col2, col3 = st.columns(3)
        col1.metric("EC2 CPU %", metrics.get("ec2_cpu_pct", "—"))
        col2.metric("RDS Connections", metrics.get("rds_connections", "—"))
        col3.metric("ALB 5xx Rate", f"{metrics.get('alb_5xx_rate', 0):.1%}" if metrics else "—")

        monthly_infra = metrics.get("monthly_infra_usd", 0)
        if monthly_infra:
            st.metric("Monthly Infra Spend", f"${monthly_infra:.0f}")

    with tab_cost:
        pct = (total_cost / budget * 100) if budget else 0
        st.metric("Daily AI Spend", f"${total_cost:.3f}", delta=f"{pct:.0f}% of ${budget:.0f} budget")

        if pct >= 100:
            st.error("Daily AI budget exceeded — non-critical AI calls paused.")
        elif pct >= 80:
            st.warning(f"AI spend at {pct:.0f}% of daily budget.")

        cost_breakdown = metrics.get("cost_by_operation_type")
        if cost_breakdown:
            st.bar_chart(cost_breakdown)

    with tab_recs:
        if not recs:
            st.caption("No recommendations yet — monitoring for patterns…")
        for rec in recs:
            with st.container(border=True):
                if persona == Persona.SA:
                    st.write(f"**{rec.type.replace('_', ' ').title()}**")
                    st.write(rec.description)
                    st.caption(f"Projected savings: {rec.projected_savings_pct:.0f}%")
                    if rec.delta_hcl:
                        with st.expander("Delta HCL"):
                            st.code(rec.delta_hcl, language="hcl")
                elif persona == Persona.PM:
                    savings = rec.projected_savings_pct
                    st.write(rec.description)
                    st.caption(f"Could save ~{savings:.0f}% on this cost category")
                else:
                    st.write(rec.description)

                if st.button("Apply", key=f"apply_{rec.id}"):
                    graph.invoke(Command(resume=rec.id), config)
                    st.rerun()
