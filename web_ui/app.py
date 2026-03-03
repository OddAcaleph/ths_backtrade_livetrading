import streamlit as st
import subprocess
import pandas as pd
import os
import glob
import sys
from datetime import datetime, timedelta
from pathlib import Path

# Add project root to sys.path
current_dir = Path(__file__).resolve().parent
project_root = current_dir.parent
if str(project_root) not in sys.path:
    sys.path.append(str(project_root))

# Import Live Trading modules
try:
    from live_trading.run_live import LiveTrader
except ImportError:
    st.error("Failed to import Live Trading modules. Please ensure 'live_trading' directory exists and is in python path.")

# Set page configuration
st.set_page_config(
    page_title="Quantitative Investment System",
    layout="wide",
    initial_sidebar_state="expanded"
)

st.title("Quantitative Investment System")

# Mode Selection
mode = st.sidebar.radio("Select Mode", ["Backtest", "Live Trading"], index=0)

# Common Helper: Scan Strategies
strategy_files = glob.glob("strategies/*.py")
strategy_files = [s for s in strategy_files if "__" not in s]

# -----------------------------------------------------------------------------
# MODE: BACKTEST
# -----------------------------------------------------------------------------
if mode == "Backtest":
    st.header("Historical Backtest")
    st.markdown("---")
    
    # Sidebar - Configuration
    st.sidebar.header("Backtest Configuration")

    # Strategy Selection
    if not strategy_files:
        st.sidebar.error("No strategy files found in 'strategies/' directory.")
        selected_strategy = None
    else:
        selected_strategy = st.sidebar.selectbox("Select Strategy", strategy_files)

    # Date Range
    col1, col2 = st.sidebar.columns(2)
    default_start = datetime.now() - timedelta(days=365)
    default_end = datetime.now()
    start_date = col1.date_input("Start Date", default_start)
    end_date = col2.date_input("End Date", default_end)

    # Capital & Benchmark
    initial_cash = st.sidebar.number_input("Initial Cash", value=1000000, step=10000, format="%d")
    benchmark = st.sidebar.text_input("Benchmark Symbol", value="000300.SH")

    # Symbols
    default_symbols = "600519.SH,000858.SZ,600036.SH"
    symbols_input = st.sidebar.text_area("Symbols (comma separated)", default_symbols, height=100)
    symbols_list = [s.strip() for s in symbols_input.split(",") if s.strip()]
    symbols_str = ",".join(symbols_list)

    # Data Source
    data_source = st.sidebar.selectbox("Data Source", ["auto", "baostock", "akshare"], index=0)

    # Advanced Options
    with st.sidebar.expander("Advanced Options"):
        refresh_data = st.checkbox("Force Refresh Data", value=False)
    
    # Run Button
    if st.sidebar.button("Run Backtest", type="primary"):
        if not selected_strategy:
            st.error("Please select a valid strategy.")
        else:
            with st.spinner(f"Running backtest for {selected_strategy}..."):
                # Prepare command
                cmd = [
                    "python3", "run_backtest.py",
                    "--strategy", selected_strategy,
                    "--start", start_date.strftime("%Y-%m-%d"),
                    "--end", end_date.strftime("%Y-%m-%d"),
                    "--cash", str(initial_cash),
                    "--symbols", symbols_str,
                    "--data-source", data_source,
                    "--output-dir", "outputs"
                ]
                
                if refresh_data:
                    cmd.append("--refresh-data")
                    
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    bufsize=1,
                    universal_newlines=True
                )
                
                # We need to capture stdout/stderr in real-time or just wait?
                # The user wants real-time logs.
                # Streamlit doesn't support easy real-time subprocess output streaming to a specific widget 
                # unless we yield it.
                
                # Let's create the tabs immediately.
                tab1, tab2, tab3, tab4, tab5 = st.tabs(["Performance Metrics", "Equity Curve (Interactive)", "Equity Curve (Static)", "Trade Summary", "Execution Log"])
                
                # Use a placeholder in the log tab
                with tab5:
                    log_area = st.empty()
                    
                full_log = []
                
                while True:
                    output = process.stdout.readline()
                    if output == '' and process.poll() is not None:
                        break
                    if output:
                        full_log.append(output)
                        # Only update every N lines or based on time to reduce flicker?
                        # Streamlit updates can be slow. 
                        # Let's just update.
                        log_area.code("".join(full_log))
                        
                # Capture any remaining stderr
                stderr_output = process.stderr.read()
                if stderr_output:
                     full_log.append("\n[STDERR]\n" + stderr_output)
                     log_area.code("".join(full_log))
                     
                if process.returncode != 0:
                    st.error("Backtest failed. Please check the logs in 'Execution Log' tab.")
                else:
                    st.success("Backtest completed successfully!")
                    
                    with tab1:
                        if os.path.exists("outputs/metrics.csv"):
                            st.subheader("Key Performance Indicators")
                            metrics_df = pd.read_csv("outputs/metrics.csv")
                            st.dataframe(metrics_df.T.rename(columns={0: "Value"}))
                        else:
                            st.warning("Metrics file not found.")

                    with tab2:
                        if os.path.exists("outputs/equity.csv"):
                            equity_df = pd.read_csv("outputs/equity.csv")
                            equity_df["date"] = pd.to_datetime(equity_df["date"])
                            
                            import altair as alt
                            
                            base = alt.Chart(equity_df).encode(
                                x=alt.X('date:T', axis=alt.Axis(format='%Y-%m-%d', title='Date'))
                            )
                            
                            # Strategy Line
                            line_strat = base.mark_line(color='blue').encode(
                                y=alt.Y('cum:Q', title='Cumulative Return', scale=alt.Scale(zero=False)),
                                tooltip=['date', alt.Tooltip('cum', title='Strategy')]
                            )
                            
                            # Benchmark Line
                            line_bench = alt.Chart(pd.DataFrame()).mark_line() # Placeholder
                            if "benchmark_cum" in equity_df.columns:
                                line_bench = base.mark_line(color='gray', strokeDash=[5, 5]).encode(
                                    y=alt.Y('benchmark_cum:Q', title='Benchmark'),
                                    tooltip=['date', alt.Tooltip('benchmark_cum', title='Benchmark')]
                                )
                            
                            # Interactive Layer
                            nearest = alt.selection_point(nearest=True, on='pointerover', fields=['date'], empty=False)
                            selectors = alt.Chart(equity_df).mark_point().encode(
                                x='date:T', opacity=alt.value(0)
                            ).add_params(nearest)
                            
                            points_strat = line_strat.mark_point().encode(opacity=alt.condition(nearest, alt.value(1), alt.value(0)))
                            text_strat = line_strat.mark_text(align='left', dx=5, dy=-5).encode(
                                text=alt.condition(nearest, alt.Text('cum:Q', format='.4f'), alt.value(' '))
                            )
                            
                            layers = [line_strat, selectors, points_strat, text_strat]
                            
                            if "benchmark_cum" in equity_df.columns:
                                points_bench = line_bench.mark_point().encode(opacity=alt.condition(nearest, alt.value(1), alt.value(0)))
                                text_bench = line_bench.mark_text(align='left', dx=5, dy=15).encode( # Offset y to avoid overlap
                                    text=alt.condition(nearest, alt.Text('benchmark_cum:Q', format='.4f'), alt.value(' '))
                                )
                                layers.extend([line_bench, points_bench, text_bench])
                                
                            rules = alt.Chart(equity_df).mark_rule(color='gray').encode(x='date:T').transform_filter(nearest)
                            layers.append(rules)
                            
                            chart = alt.layer(*layers).properties(
                                width='container', height=600
                            ).interactive()
                            
                            st.altair_chart(chart, use_container_width=True)
                        else:
                            st.info("Equity curve data (equity.csv) not found.")
                        
                    with tab3:
                        if os.path.exists("outputs/report.png"):
                            st.image("outputs/report.png", caption="Backtest Report", use_container_width=True)
                        else:
                            st.warning("Report image not found.")
                            
                    with tab4:
                        if os.path.exists("outputs/symbol_summary.csv"):
                            st.subheader("Per-Symbol Performance")
                            summary_df = pd.read_csv("outputs/symbol_summary.csv")
                            st.dataframe(summary_df, use_container_width=True)
                        else:
                            st.info("No trade summary generated.")

# -----------------------------------------------------------------------------
# MODE: LIVE TRADING
# -----------------------------------------------------------------------------
elif mode == "Live Trading":
    st.header("Live Trading Simulation")
    st.markdown("---")
    
    # Initialize Session State
    if "live_results" not in st.session_state:
        st.session_state.live_results = None
    if "account_updated" not in st.session_state:
        st.session_state.account_updated = False
    
    # Sidebar - Configuration
    st.sidebar.header("Live Configuration")
    
    # Account Management
    st.sidebar.subheader("Account")
    
    # Scan accounts
    account_dir = Path("live_trading/portfolios")
    account_files = glob.glob(str(account_dir / "*.json"))
    account_names = sorted([Path(f).stem for f in account_files])
    
    # Determine default index (kept for compatibility if key is missing)
    default_index = 0
    if "selected_account_index" in st.session_state:
        # Check if we asked for a new account selection
        target_index = st.session_state["selected_account_index"]
        # Need to re-verify against current sorted list length
        if target_index <= len(account_names):
             default_index = target_index
    elif account_names:
        default_index = 1
    
    # Dropdown for selecting account or creating new
    # Removed key="account_selector" to avoid StreamlitAPIException and rely on manual index control
    account_option = st.sidebar.selectbox("Select Account", ["Create New..."] + account_names, index=default_index)
    
    selected_account = None
    if account_option == "Create New...":
        new_acc_name = st.sidebar.text_input("New Account Name")
        new_acc_cash = st.sidebar.number_input("Initial Cash", value=1000000.0)
        if st.sidebar.button("Create Account"):
            if new_acc_name:
                trader = LiveTrader(new_acc_name, initial_cash=new_acc_cash, reset_cash=True)
                st.sidebar.success(f"Created account {new_acc_name}")
                
                # Calculate new index for next run
                # Re-fetch and sort to be sure
                new_files = glob.glob(str(account_dir / "*.json"))
                new_names = sorted([Path(f).stem for f in new_files])
                if new_acc_name in new_names:
                    # +1 because of "Create New..." at index 0
                    st.session_state["selected_account_index"] = new_names.index(new_acc_name) + 1
                
                st.rerun()
            else:
                st.sidebar.error("Please enter account name")
    else:
        selected_account = account_option
        
    if selected_account:
        # Load Trader (Do NOT pass initial_cash here to avoid reset, unless user wants to)
        # We instantiate it to read data
        trader = LiveTrader(selected_account)
        
        # Account Header with Delete Button
        col_title, col_del = st.columns([5, 1])
        with col_title:
             # st.subheader(f"Account: {selected_account}") # Already clear from selectbox
             pass
        with col_del:
             if st.button("Delete Account", type="primary"):
                 st.session_state["confirm_delete"] = selected_account

        # Delete Confirmation Dialog
        if st.session_state.get("confirm_delete") == selected_account:
             st.warning(f"Are you sure you want to permanently delete account '{selected_account}'?")
             col_confirm, col_cancel = st.columns(2)
             if col_confirm.button("Yes, Delete"):
                 if trader.am.delete():
                     st.success(f"Account '{selected_account}' deleted.")
                     del st.session_state["confirm_delete"]
                     st.rerun()
                 else:
                     st.error("Failed to delete account.")
             if col_cancel.button("Cancel"):
                 del st.session_state["confirm_delete"]
                 st.rerun()
        
        # Display Portfolio Status
        col1, col2, col3 = st.columns(3)
        col1.metric("Cash", f"{trader.am.cash:,.2f}")
        col2.metric("Total Value", f"{trader.am.total_value:,.2f}")
        
        # PnL Calculation
        total_pnl = sum(p.get('pnl', 0) for p in trader.am.positions.values())
        total_cost = sum(p.get('cost', 0) * p['quantity'] for p in trader.am.positions.values())
        total_pnl_pct = (total_pnl / total_cost * 100) if total_cost > 0 else 0.0
        col3.metric("Total PnL", f"{total_pnl:,.2f}", f"{total_pnl_pct:.2f}%")
        
        # Positions Table
        st.subheader("Current Positions")
        positions_data = []
        for sym, pos in trader.am.positions.items():
            positions_data.append({
                "Symbol": sym,
                "Quantity": pos['quantity'],
                "Cost": pos.get('cost', 0),
                "Market Value": pos.get('market_value', 0),
                "PnL": pos.get('pnl', 0),
                "PnL %": pos.get('pnl_pct', 0) * 100
            })
        if positions_data:
            st.dataframe(pd.DataFrame(positions_data).style.format({
                "Cost": "{:.2f}",
                "Market Value": "{:.2f}",
                "PnL": "{:.2f}",
                "PnL %": "{:.2f}%"
            }))
        else:
            st.info("No positions currently held.")
            
        st.markdown("---")
        
        # Market Data Preview
        st.subheader("Market Data Preview")
        preview_symbols = trader.am.universe
        if not preview_symbols:
            st.info("No symbols in universe.")
        else:
             # Let user select symbols to view
             selected_view_symbols = st.multiselect("Select symbols to view history", preview_symbols, default=preview_symbols[:3])
             if selected_view_symbols:
                 # Fetch data using MockEnv/DataProvider logic
                 # We can use the trader's internal env or create a temporary one?
                 # LiveTrader doesn't expose env directly easily without running analysis.
                 # Let's instantiate a DataProvider directly or use a helper.
                 from mindgo_api.data import DataProvider, DataConfig
                 dp = DataProvider(DataConfig(data_dir=Path("data"), data_source="auto"))
                 
                 end_date_str = datetime.now().strftime("%Y-%m-%d")
                 # Fetch all available history (or a very long period, e.g. 5 years)
                 # Using "2020-01-01" as a reasonable start for "full history" view in this context
                 # or we can use None to let DataProvider decide (it usually defaults to 1990 if not specified for refresh, 
                 # but for get_ashare_history it might need a start).
                 # Use a dynamic long range.
                 start_date_str = "2020-01-01" 
                  
                 # Allow user to pick date range for view
                 range_input = st.date_input(
                       "Data View Range",
                       value=(datetime(2023, 1, 1), datetime.now()),
                       min_value=datetime(2010, 1, 1),
                       max_value=datetime.now()
                 )
                   
                 if isinstance(range_input, tuple) and len(range_input) == 2:
                       start_date_str = range_input[0].strftime("%Y-%m-%d")
                       end_date_str = range_input[1].strftime("%Y-%m-%d")
                   
                 tabs = st.tabs(selected_view_symbols)
                 for i, sym in enumerate(selected_view_symbols):
                     with tabs[i]:
                         with st.spinner(f"Fetching data for {sym}..."):
                              df = dp.get_ashare_history(sym, start_date_str, end_date_str)
                              if df is not None and not df.empty:
                                  # Use altair for interactive chart with tooltips and crosshairs
                                  import altair as alt
                                  
                                  df["date"] = pd.to_datetime(df["date"])
                                  
                                  # Create base chart
                                  base = alt.Chart(df).encode(
                                      x=alt.X('date:T', axis=alt.Axis(format='%Y-%m-%d', title='Date'))
                                  )
                                  
                                  # Candlestick Chart
                                  open_close_color = alt.condition("datum.open <= datum.close",
                                                                 alt.value("#FF0000"),  # Red for up
                                                                 alt.value("#00FF00"))  # Green for down

                                  rule = base.mark_rule().encode(
                                      y=alt.Y('low:Q', title='Price', scale=alt.Scale(zero=False)),
                                      y2=alt.Y2('high:Q'),
                                      color=open_close_color,
                                      tooltip=['date', 'open', 'high', 'low', 'close', 'volume']
                                  )

                                  bar = base.mark_bar().encode(
                                      y='open:Q',
                                      y2=alt.Y2('close:Q'),
                                      color=open_close_color,
                                      tooltip=['date', 'open', 'high', 'low', 'close', 'volume']
                                  )
                                  
                                  # Selection for interactive crosshair
                                  nearest = alt.selection_point(nearest=True, on='pointerover',
                                                                fields=['date'], empty=False)
                                  
                                  # Transparent selectors across the chart. This is what tells us
                                  # the x-value of the cursor
                                  selectors = alt.Chart(df).mark_point().encode(
                                      x='date:T',
                                      opacity=alt.value(0),
                                  ).add_params(
                                      nearest
                                  )
                                  
                                  # Draw text labels near the points, and highlight based on selection
                                  # We use close price for the text label
                                  text = base.mark_text(align='left', dx=5, dy=-5).encode(
                                      y='close:Q',
                                      text=alt.condition(nearest, 'close:Q', alt.value(' '))
                                  )
                                  
                                  # Draw a rule at the location of the selection
                                  rules = alt.Chart(df).mark_rule(color='gray').encode(
                                      x='date:T',
                                  ).transform_filter(
                                      nearest
                                  )
                                  
                                  # Combine everything
                                  chart = alt.layer(
                                      rule, bar, selectors, rules, text
                                  ).properties(
                                      width='container',
                                      height=500
                                  ).interactive()
                                  
                                  st.altair_chart(chart, use_container_width=True)
                                  
                                  # Data Table (expandable)
                                  with st.expander("View Historical Data Table"):
                                      st.dataframe(df.sort_values("date", ascending=False), use_container_width=True)
                              else:
                                  st.warning(f"No data found for {sym}")

        st.markdown("---")
        
        # Run Simulation Panel
        st.subheader("Run Strategy Analysis")
        
        c1, c2, c3 = st.columns([2, 1, 1])
        with c1:
            if not strategy_files:
                st.error("No strategy files found.")
                live_strategy = None
            else:
                live_strategy = st.selectbox("Select Strategy", strategy_files, key="live_strat")
        with c2:
            sim_date = st.date_input("Analysis Date", datetime.now(), help="The strategy will run based on data up to this date. Signals generated are intended for the NEXT trading day.", key="live_date")
        with c3:
            # Universe override
            universe_input = st.text_input("Universe Override (Optional)", placeholder="e.g. 600000.SH,000001.SZ")
            
        if st.button("Generate Signals", type="primary"):
            with st.spinner("Running Strategy Logic..."):
                universe = universe_input.split(",") if universe_input else None
                # Re-init trader with universe if needed
                if universe:
                    trader.am.universe = universe
                
                # Run
                results = trader.run_analysis(live_strategy, current_dt=datetime.combine(sim_date, datetime.min.time()))
                st.session_state.live_results = results
                st.session_state.account_updated = False # Reset flag
                
        # Show Results & Execute
        if st.session_state.live_results and not st.session_state.account_updated:
            st.subheader(f"Recommended Actions (Target: Next Trading Day after {sim_date.strftime('%Y-%m-%d')})")
            recs = st.session_state.live_results["recommendations"]
            
            if not recs:
                st.info("No significant actions recommended by strategy.")
            else:
                # Create editable dataframe
                recs_df = pd.DataFrame(recs)
                # Select columns to show/edit
                display_df = recs_df[["symbol", "action", "quantity", "price", "reason", "est_value", "target_pct"]]
                
                # Allow user to edit quantity and price
                edited_df = st.data_editor(
                    display_df,
                    column_config={
                        "quantity": st.column_config.NumberColumn("Quantity", min_value=0, step=100),
                        "price": st.column_config.NumberColumn("Price", format="%.2f"),
                    },
                    num_rows="dynamic", # Allow adding/deleting rows
                    key="orders_editor"
                )
                
                # Execute Button
                if st.button("Execute Confirmed Orders"):
                    success_count = 0
                    fail_count = 0
                    
                    for index, row in edited_df.iterrows():
                        # We need to find the original action type if not edited?
                        # Actually the user can't edit 'action' easily in data_editor without dropdown, 
                        # let's assume they only edit qty/price.
                        
                        sym = row['symbol']
                        qty = row['quantity']
                        price = row['price']
                        action = row['action']
                        reason = row['reason']
                        
                        if qty > 0:
                            if trader.execute_order(sym, qty, price, action, reason):
                                success_count += 1
                            else:
                                fail_count += 1
                                
                    if success_count > 0:
                        st.success(f"Successfully executed {success_count} orders.")
                        st.session_state.account_updated = True
                        st.session_state.live_results = None # Clear results
                        st.rerun() # Refresh dashboard
                    if fail_count > 0:
                        st.error(f"Failed to execute {fail_count} orders (check logs).")
                        
st.markdown("---")
st.markdown("*Note: Run this app from the project root directory using `streamlit run web_ui/app.py`*")
