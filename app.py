"""Local Failure-Aware CI dashboard. Run with streamlit run app.py."""
import hashlib
import json
import altair as alt
import numpy as np
import pandas as pd
import streamlit as st
from src.dashboard_data import (PROJECT_ROOT,fingerprint,DashboardService,validation_data,
    parse_feature_csv,csv_download,add_history,ci_outcome_data)
from src.explain import report_markdown
from src import code_scan, github_connect, insights, ui

st.set_page_config(page_title="Failure-aware CI",page_icon=":material/monitoring:",layout="wide")
ui.apply()
ROOT = PROJECT_ROOT
st.session_state.setdefault("prediction_history",[])
st.session_state.setdefault("last_explanation",None)

# Kept deliberately short: these four are what a new person actually
# needs to use the tool day-to-day. Everything else (tuning, raw model
# metrics, logs) is real and still works, but it's for the person
# maintaining the model, not for using it — so it lives one click away
# under "Advanced", not in the main list.
CORE_VIEWS = ["Overview","Connect to GitHub","What-if simulator"]
ADVANCED_VIEWS = ["Predict from CSV","Explore builds","Threshold planner","Repository insights",
    "Global drivers","Model results","CI outcome history","Session history"]
VIEWS = CORE_VIEWS + ADVANCED_VIEWS
ICONS = {"Overview":":material/space_dashboard:","Connect to GitHub":":material/link:",
    "Explore builds":":material/manage_search:",
    "What-if simulator":":material/tune:","Predict from CSV":":material/upload_file:",
    "Threshold planner":":material/balance:","Repository insights":":material/hub:",
    "Global drivers":":material/insights:","Model results":":material/fact_check:",
    "CI outcome history":":material/history:","Session history":":material/list_alt:"}

st.session_state.setdefault("view","Overview")

def _set_view(source_key,other_key):
    st.session_state.view = st.session_state[source_key]
    # Clear the other nav control's remembered choice so it falls back to
    # "nothing selected" next render, instead of silently re-showing a
    # stale pick that would make the next click on it look like a no-op.
    st.session_state.pop(other_key,None)

with st.sidebar:
    st.html('<div class="fa-brand">Failure-aware CI</div><div class="fa-brand-sub">Build-risk prediction before the pipeline runs</div>')
    core_index = CORE_VIEWS.index(st.session_state.view) if st.session_state.view in CORE_VIEWS else None
    st.radio("Navigate",CORE_VIEWS,key="view_primary",index=core_index,
        format_func=lambda v:f"{ICONS[v]} {v}",label_visibility="collapsed",
        on_change=_set_view,args=("view_primary","view_advanced"))
    with st.expander("Advanced (for the project maintainer)"):
        adv_index = ADVANCED_VIEWS.index(st.session_state.view) if st.session_state.view in ADVANCED_VIEWS else None
        st.selectbox("More views",ADVANCED_VIEWS,key="view_advanced",index=adv_index,
            format_func=lambda v:f"{ICONS[v]} {v}",placeholder="Choose a view…",
            on_change=_set_view,args=("view_advanced","view_primary"))
    view = st.session_state.view
    st.html('<div class="fa-side-note">Local research dashboard on historical data. GitHub Actions integration is active in the project repository.<br><br><b>All mandatory CI checks remain required.</b></div>')

@st.cache_resource(max_entries=2,show_spinner="Loading the verified prediction model…")
def get_service(root,signature):
    return DashboardService(root)

@st.cache_data(max_entries=2,show_spinner="Loading historical builds…")
def get_validation(root,signature,_service):
    return validation_data(root,_service)

try:
    signature = fingerprint(ROOT)
    service = get_service(str(ROOT),signature)
    features,builds = get_validation(str(ROOT),signature,service)
except (FileNotFoundError,ValueError,KeyError,OSError) as exc:
    st.error("The dashboard could not load its verified local model or dataset.")
    st.caption(str(exc))
    st.info("Check docs/DASHBOARD.md for the required files and recovery commands.")
    st.stop()

THRESHOLDS = service.engine.bundle["thresholds"]
MODEL_FEATURES = list(service.engine.bundle["features"])

def research_note():
    st.caption("Model: enhanced Random Forest · score bands selected on validation data · "
               "research baseline: many warnings are false alarms, and a low score does not guarantee a passing build.")

def pct(v,digits=1):
    return "–" if v is None or (isinstance(v,float) and np.isnan(v)) else f"{v:.{digits}%}"

# ---------------------------------------------------------------- explanation panel
def show_prediction(frame,input_id,source,actual="Unknown"):
    if st.button("Analyze this build",type="primary",key="analyze",icon=":material/search_insights:"):
        try:
            with st.spinner("Computing prediction and explanation…"):
                result = service.explain(frame)
            st.session_state.last_explanation = {"input_id":input_id,"result":result}
            st.session_state.prediction_history = add_history(st.session_state.prediction_history,result,source,actual)
        except (ValueError,AssertionError,TypeError) as exc:
            st.session_state.last_explanation = None
            st.error("This input could not be explained. Check its feature values.")
            st.caption(str(exc))
    saved = st.session_state.last_explanation
    if saved is None or saved["input_id"]!=input_id:
        st.caption("Select **Analyze this build** to see its score, the signals behind it and the suggested CI order.")
        return
    result = saved["result"]
    with st.container(border=True):
        with st.container(horizontal=True):
            st.metric("Estimated failure probability",f"{result['failure_probability']:.1%}",
                      delta=f"{100*(result['failure_probability']-result['base_probability']):+.1f} pts vs background average",
                      delta_color="inverse",border=False)
            st.metric("Risk band",result["risk_level"],border=False)
            st.metric("Recorded outcome",actual,border=False)
        ui.risk_meter(result["failure_probability"],THRESHOLDS)
        if result["missing_input_features"]:
            st.warning(result["input_quality_note"])
        else:
            st.caption(result["input_quality_note"])
    left,right = st.columns([3,2],gap="large")
    with left:
        st.subheader("What influenced this score")
        factors = result["top_increasing_signals"]+result["top_decreasing_signals"]
        c = ui.signal_chart(factors,insights.label)
        if c is None:
            st.info("No individual signal changed the background score.")
        else:
            ui.chart(c)
        st.caption("Black bars raise the score; green bars lower it. These are model associations, not proven failure causes.")
    with right:
        with st.container(border=True):
            st.subheader("Recommended CI order")
            st.html(ui.badge(result["risk_level"]))
            for i,action in enumerate(result["ci_recommendation"]["priority"],start=1):
                st.markdown(f"**{i}.** {action}")
            st.success("Run all mandatory checks before merging.",icon=":material/verified:")
            st.caption("Advice only: the dashboard does not schedule or skip tests.")
    with st.expander("Full explanation and input values"):
        table = pd.DataFrame(result["all_contributions"])[["feature","input_value","value_used","input_was_missing","contribution_percentage_points"]]
        table.insert(0,"label",table.feature.map(insights.label))
        table = table.drop(columns="feature")
        table.columns = ["Signal","Supplied value","Model value","Input missing","Effect (percentage points)"]
        st.dataframe(table,hide_index=True)
        st.caption(f"Background score: {result['base_probability']:.2%} · Reconstruction error: {result['additivity_error']:.3g}")
        st.caption("Attribution method: "+result["attribution_method"])
    report = {"risk_thresholds":THRESHOLDS,"rows":[result]}
    with st.container(horizontal=True):
        st.download_button("Download explanation JSON",json.dumps(report,indent=2,allow_nan=False),file_name="build_explanation.json",mime="application/json",icon=":material/data_object:")
        st.download_button("Download readable report",report_markdown(report),file_name="build_explanation.md",mime="text/markdown",icon=":material/description:")

# ---------------------------------------------------------------- views
if view=="Overview":
    h = insights.headline(builds)
    st.html(f'''<div class="fa-hero"><div class="fa-eyebrow" style="color:#B9D0C3">Failure-aware continuous integration</div>
<h2>Know which builds are likely to break before the pipeline runs.</h2>
<p>A Random Forest scores every build from its commit size and the project's and author's recent CI history, using only
information available at start time. Risky builds get early warnings and failure-detecting checks first; every mandatory check still runs.</p>
<div class="fa-hero-stats"><div><b>{h["lift_high_vs_low"]:.1f}×</b><span>more failures in HIGH than LOW</span></div>
<div><b>{h["failures_in_high"]:.0%}</b><span>of failures flagged HIGH, using {h["high_share"]:.0%} of builds</span></div>
<div><b>{h["low_failure_rate"]:.1%}</b><span>failure rate in the LOW band</span></div>
<div><b>{h["builds"]:,}</b><span>validation builds · {h["repositories"]} repositories</span></div></div></div>''')
    research_note()
    bands = insights.band_table(builds)
    left,right = st.columns(2,gap="large")
    with left:
        st.subheader("Failure rate by risk band")
        base = alt.Chart(bands).encode(x=alt.X("Risk band:N",sort=insights.RISK_ORDER,title=None,axis=alt.Axis(labelAngle=0,labelFontSize=13,labelColor=ui.BLACK)))
        bars = base.mark_bar(cornerRadiusTopLeft=6,cornerRadiusTopRight=6,size=70).encode(
            y=alt.Y("Observed failure rate:Q",axis=alt.Axis(format="%"),title="Builds that actually failed"),
            color=alt.Color("Risk band:N",scale=alt.Scale(domain=list(ui.RISK_COLORS),range=list(ui.RISK_COLORS.values())),legend=None),
            tooltip=["Risk band","Builds",alt.Tooltip("Observed failure rate:Q",format=".1%")])
        text = base.mark_text(dy=-10,font="Space Grotesk",fontSize=15,fontWeight=700,color=ui.BLACK).encode(
            y="Observed failure rate:Q",text=alt.Text("Observed failure rate:Q",format=".1%"))
        rule = alt.Chart(pd.DataFrame({"y":[h["failure_rate"]]})).mark_rule(strokeDash=[5,4],color=ui.INK_60).encode(y="y:Q")
        ui.chart((bars+text+rule).properties(height=300))
        st.caption(f"Dashed line: overall failure rate ({h['failure_rate']:.1%}). Bands are frozen communication labels.")
    with right:
        st.subheader("Where the failures land")
        long = bands.melt(id_vars="Risk band",value_vars=["Share of builds","Share of all failures"],var_name="Measure",value_name="Share")
        ui.chart(alt.Chart(long).mark_bar(cornerRadiusEnd=4,height=18).encode(
            y=alt.Y("Risk band:N",sort=insights.RISK_ORDER,title=None),yOffset=alt.YOffset("Measure:N",sort=["Share of builds","Share of all failures"]),
            x=alt.X("Share:Q",axis=alt.Axis(format="%"),title=None),
            color=alt.Color("Measure:N",scale=alt.Scale(domain=["Share of builds","Share of all failures"],range=[ui.FOREST_300,ui.BLACK]),legend=alt.Legend(orient="bottom",title=None)),
            tooltip=["Risk band","Measure",alt.Tooltip("Share:Q",format=".1%")]).properties(height=300))
        st.caption("HIGH holds a small share of builds but a much larger share of the real failures.")
    st.subheader("How a prediction is made")
    ui.steps([("Collect","Commit size plus build history from Git and the CI system."),
        ("Replay history","Only builds that finished before this one started are counted, so no future data leaks in."),
        ("Score","A frozen Random Forest estimates the failure probability."),
        ("Explain","SHAP shows which signals moved the score up or down."),
        ("Advise","Suggests a CI order by risk band. Required checks are never skipped.")])

elif view=="Connect to GitHub":
    ui.header("Live GitHub check","Connect to GitHub",
        "Link your own GitHub account so this dashboard can read real code from your repositories.")

    if not st.session_state.get("gh_token"):
        with st.container(border=True):
            st.markdown("**Step 1 — get a key from GitHub**")
            st.caption("This is a Personal Access Token: a password made just for apps like this one, not your real GitHub password.")
            st.link_button("Get a GitHub key",
                "https://github.com/settings/tokens/new?description=failure-aware-ci&scopes=repo",
                icon=":material/open_in_new:")
            st.caption("Tick the **repo** box so it can read your code and later open pull requests, then click **Generate token** and copy it.")
            st.markdown("**Step 2 — paste it here**")
            token = st.text_input("GitHub key",type="password",key="gh_token_input",placeholder="ghp_...")
            if st.button("Connect",type="primary",icon=":material/link:",key="gh_connect_btn"):
                if not token:
                    st.warning("Paste your key first.")
                else:
                    try:
                        with st.spinner("Checking your key with GitHub…"):
                            who = github_connect.whoami(token)
                        st.session_state.gh_token = token
                        st.session_state.gh_user = who
                        st.session_state.pop("gh_repos",None)
                        st.rerun()
                    except github_connect.GitHubConnectError as exc:
                        st.error(str(exc))
            st.caption("Your key stays in this browser tab only. It is never saved to disk and never shown in logs.")
    else:
        who = st.session_state.gh_user
        with st.container(border=True):
            left,mid,right = st.columns([1,5,2])
            with left:
                if who.get("avatar_url"):
                    st.image(who["avatar_url"],width=48)
            with mid:
                st.markdown(f"**Connected as {who['login']}**")
                st.caption("This dashboard can now read your repositories using this key.")
            with right:
                if st.button("Disconnect",icon=":material/link_off:",key="gh_disconnect_btn"):
                    for key in ("gh_token","gh_user","gh_repos","gh_repo_choice"):
                        st.session_state.pop(key,None)
                    st.rerun()

        st.subheader("Choose a repository")
        if "gh_repos" not in st.session_state:
            try:
                with st.spinner("Loading your repositories…"):
                    st.session_state.gh_repos = github_connect.list_repos(st.session_state.gh_token)
            except github_connect.GitHubConnectError as exc:
                st.error(str(exc))
                st.session_state.gh_repos = []
        repos = st.session_state.gh_repos
        if repos:
            repo = st.selectbox("Repository",repos,key="gh_repo_choice")
            st.caption("This checks small HTML, CSS and JavaScript files (and Python) — big repos may only have part of their files checked.")
            if st.button("Check this repository",type="primary",icon=":material/fact_check:",key="gh_check_repo_btn"):
                try:
                    with st.spinner("Pulling the code from GitHub and checking it…"):
                        pulled = github_connect.fetch_repo_files(st.session_state.gh_token,repo)
                        found = code_scan.scan_files(pulled["files"])
                    for key in [k for k in st.session_state if k.startswith("gh_fix_")]:
                        st.session_state.pop(key,None)
                    st.session_state.gh_scan = {"repo":repo,"ref":pulled["ref"],"files":pulled["files"],
                        "checked":len(pulled["files"]),"skipped":pulled["skipped"],"results":found,
                        "fixed_files":{},"applied_count":0,"pr":None}
                except github_connect.GitHubConnectError as exc:
                    st.error(str(exc))

            scan = st.session_state.get("gh_scan")
            if scan and scan["repo"]==repo:
                st.divider()
                total_issues = sum(len(v) for v in scan["results"].values())
                if total_issues==0:
                    st.success(f"No small mistakes found in the {scan['checked']} file(s) checked on **{scan['ref']}**. Nice and clean.")
                else:
                    files_word = "file" if len(scan["results"])==1 else "files"
                    st.warning(f"Found {total_issues} small issue(s) across {len(scan['results'])} {files_word}, "
                        f"out of {scan['checked']} file(s) checked on **{scan['ref']}**.")
                    fixable_total = sum(1 for issues in scan["results"].values() for iss in issues if iss.fixable)
                    for path,issues in scan["results"].items():
                        with st.expander(f"{path}  ·  {len(issues)} issue(s)"):
                            for idx,issue in enumerate(issues):
                                where = f"Line {issue.line}: " if issue.line else ""
                                if issue.fixable:
                                    st.checkbox(f"{where}{issue.message}",value=True,key=f"gh_fix_{path}_{idx}")
                                else:
                                    st.markdown(f"- {where}{issue.message}  *(needs a manual look — not auto-fixed)*")
                    if fixable_total>0:
                        st.markdown(f"**{fixable_total} of these can be fixed automatically.** Untick any you don't want changed above.")
                        if st.button("Apply approved fixes",type="primary",icon=":material/auto_fix_high:",key="gh_apply_fixes_btn"):
                            updated_files,applied_count = {},0
                            for path,issues in scan["results"].items():
                                approved = [iss for idx,iss in enumerate(issues)
                                    if iss.fixable and st.session_state.get(f"gh_fix_{path}_{idx}",True)]
                                if approved:
                                    updated_files[path] = code_scan.apply_fixes(scan["files"][path],approved)
                                    applied_count += len(approved)
                            scan["fixed_files"],scan["applied_count"],scan["pr"] = updated_files,applied_count,None
                            st.session_state.gh_scan = scan
                        if scan.get("fixed_files"):
                            files_changed = "file" if len(scan["fixed_files"])==1 else "files"
                            st.success(f"Applied {scan['applied_count']} fix(es) across {len(scan['fixed_files'])} {files_changed}, "
                                "ready to send. Your **main branch is not touched** — this opens a separate pull request for you to review and merge yourself.")
                            if st.button("Send as pull request",type="primary",icon=":material/call_merge:",key="gh_send_pr_btn"):
                                try:
                                    with st.spinner("Creating a branch and opening a pull request on GitHub…"):
                                        pr = github_connect.open_fix_pull_request(
                                            st.session_state.gh_token,repo,scan["ref"],
                                            scan["fixed_files"],scan["applied_count"])
                                    scan["pr"] = pr
                                    st.session_state.gh_scan = scan
                                except github_connect.GitHubConnectError as exc:
                                    st.error(str(exc))
                            if scan.get("pr"):
                                st.success(f"Pull request #{scan['pr']['number']} opened on branch `{scan['pr']['branch']}`. "
                                    "All your normal required checks will run on it as usual.")
                                st.link_button("Open the pull request on GitHub",scan["pr"]["url"],icon=":material/open_in_new:")
                    else:
                        st.caption("None of the issues found here can be safely auto-fixed — they need a human look.")
                if scan["skipped"]:
                    st.caption(f"{len(scan['skipped'])} file(s) were skipped (too large or not a text file).")
        else:
            st.info("No repositories were found for this key.")

elif view=="Explore builds":
    ui.header("Historical data","Explore builds","Recorded validation builds with known outcomes. Outcomes are shown for comparison and are never prediction inputs. Times are UTC.")
    research_note()
    with st.container(horizontal=True):
        repository = st.selectbox("Repository",["All repositories"]+sorted(builds.repository.unique().tolist()),key="repository")
        risk = st.selectbox("Risk band",["All risk levels","LOW","MEDIUM","HIGH"],key="risk_filter")
    filtered = builds
    if repository!="All repositories":
        filtered = filtered[filtered.repository.eq(repository)]
    if risk!="All risk levels":
        filtered = filtered[filtered.risk_level.eq(risk)]
    with st.container(horizontal=True):
        st.metric("Builds in view",f"{len(filtered):,}",border=True)
        st.metric("High-risk builds",f"{filtered.risk_level.eq('HIGH').sum():,}",border=True)
        st.metric("Recorded failures",f"{filtered.actual_outcome.eq('Failed').sum():,}",border=True)
        st.metric("Observed failure rate",pct(filtered.actual_outcome.eq('Failed').mean()) if len(filtered) else "–",border=True)
    if filtered.empty:
        st.info("No builds match these filters. Choose a different repository or risk band.")
    else:
        shown = filtered.sort_values("started_at",ascending=False).head(200)
        display = shown[["repository","started_at","risk_level","failure_probability","actual_outcome"]].copy()
        display.columns = ["Repository","Build time (UTC)","Risk","Failure probability","Actual outcome"]
        st.dataframe(display,hide_index=True,height=290,column_config={
            "Failure probability":st.column_config.ProgressColumn(format="percent",min_value=0,max_value=max(.3,float(display["Failure probability"].max())))})
        st.caption(f"Showing the newest {len(shown)} matching builds.")
        position = st.selectbox("Build to inspect",shown.row_position.tolist(),
            format_func=lambda n:f"{builds.iloc[n].repository} · {builds.iloc[n].started_at:%Y-%m-%d %H:%M} UTC · {str(builds.iloc[n].commit_sha)[:8]} · row {n}",
            key="build_position")
        row = builds.iloc[int(position)]
        show_prediction(features.iloc[[int(position)]],f"validation:{signature}:{position}",
            f"Historical row {position}",row.actual_outcome)
        st.download_button("Download filtered predictions",csv_download(filtered.drop(columns=["row_position"])),
            file_name="historical_predictions.csv",mime="text/csv",icon=":material/download:")

elif view=="What-if simulator":
    ui.header("Interactive","What-if simulator","Change a commit's size, timing and history and watch the risk respond. Starts from the training medians the model uses for missing values.")
    defaults = insights.what_if_defaults(service)
    derived = "total_churn" if {"total_churn","lines_added","lines_deleted"}<=set(MODEL_FEATURES) else None
    SLIDER_COUNTS = {"files_changed_total","lines_added","lines_deleted"}
    def to_widget(f,v):
        kind = insights.feature_kind(f)
        if kind=="rate": return int(round(100*min(max(v,0),1)))
        if kind in ("hour","day"): return int(round(v))
        if f in SLIDER_COUNTS: return int(round(max(v,0)))
        return float(max(v,0))
    def from_widget(f,v):
        return v/100 if insights.feature_kind(f)=="rate" else float(v)
    def load(values):
        for f in MODEL_FEATURES:
            v = values.get(f)
            v = defaults[f] if v is None or pd.isna(v) else v
            st.session_state["wi_"+f] = to_widget(f,v)
    if "wi_"+MODEL_FEATURES[0] not in st.session_state:
        load(defaults)
    ranked = builds.failure_probability.to_numpy()
    with st.container(horizontal=True):
        st.button("Typical build",on_click=load,args=(defaults,),icon=":material/restart_alt:",key="preset_typical")
        st.button("Riskiest validation build",on_click=load,args=(features.iloc[int(np.argmax(ranked))].to_dict(),),icon=":material/warning:",key="preset_risky")
        st.button("Safest validation build",on_click=load,args=(features.iloc[int(np.argmin(ranked))].to_dict(),),icon=":material/shield:",key="preset_safe")
    def group(f):
        if "author" in f: return "Author history"
        if f in ("day_of_week","hour_of_day"): return "Timing"
        if any(k in f for k in ("project","recent","consecutive","time_since","history_build")): return "Project history"
        if f in ("files_changed_total","lines_added","lines_deleted","total_churn","directories_changed"): return "Commit size"
        return "Other signals"
    groups = {}
    for f in MODEL_FEATURES:
        if f!=derived:
            groups.setdefault(group(f),[]).append(f)
    inputs, out = st.columns([3,2],gap="large")
    with inputs, st.container(border=True):
        for name in ["Commit size","Timing","Project history","Author history","Other signals"]:
            if name not in groups:
                continue
            with st.expander(name,expanded=name in ("Commit size","Project history")):
                cols = st.columns(2)
                for i,f in enumerate(groups[name]):
                    kind, key, col = insights.feature_kind(f), "wi_"+f, cols[i%2]
                    if kind=="rate":
                        col.slider(insights.label(f)+" (%)",0,100,key=key)
                    elif kind=="hour":
                        col.slider(insights.label(f),0,23,key=key)
                    elif kind=="day":
                        col.select_slider(insights.label(f),options=list(range(7)),format_func=lambda d:insights.DAY_NAMES[d],key=key)
                    else:
                        # Use sliders for commit-size features to make large changes easy;
                        # keep number_input for history/count features that need precision.
                        if f in ("files_changed_total","lines_added","lines_deleted"):
                            top = int(max(float(np.nanquantile(features[f].dropna(),.99)),50))
                            col.slider(insights.label(f),0,top*2,key=key)
                        elif "hours" in f:
                            col.number_input(insights.label(f),min_value=0.0,step=1.0,format="%.1f",key=key)
                        elif f in ("history_build_count","author_history_count"):
                            col.number_input(insights.label(f),min_value=0.0,step=50.0,format="%.0f",key=key)
                        else:
                            col.number_input(insights.label(f),min_value=0.0,step=1.0,format="%.0f",key=key)
    scenario = {f:from_widget(f,st.session_state["wi_"+f]) for f in MODEL_FEATURES if f!=derived}
    if derived:
        scenario[derived] = scenario["lines_added"]+scenario["lines_deleted"]
    frame = pd.DataFrame([scenario])[MODEL_FEATURES]
    pred = service.predict(frame).iloc[0]
    typical = service.predict(pd.DataFrame([defaults])[MODEL_FEATURES]).iloc[0]
    with out:
        with st.container(border=True):
            st.metric("Scenario failure probability",f"{pred.failure_probability:.2%}",
                delta=f"{100*(pred.failure_probability-typical.failure_probability):+.2f} pp vs typical",delta_color="inverse")
            st.html(ui.badge(pred.risk_level))
            ui.risk_meter(pred.failure_probability,THRESHOLDS)
            if derived:
                st.caption(f"Total churn is derived: {scenario[derived]:,.0f} lines (added + deleted).")
        with st.container(border=True):
            st.subheader("Sensitivity")
            options = [f for f in MODEL_FEATURES if f!=derived]
            target = st.selectbox("Vary one signal, keep the rest fixed",options,format_func=insights.label,key="wi_sweep")
            kind = insights.feature_kind(target)
            if kind=="rate": grid = np.linspace(0,1,41)
            elif kind=="hour": grid = np.arange(24.)
            elif kind=="day": grid = np.arange(7.)
            else:
                top = float(np.nanquantile(features[target].to_numpy(dtype=float),.98)) if features[target].notna().any() else 1.0
                grid = np.linspace(0,max(top,scenario[target]*1.5,1.0),41)
            sweep = pd.DataFrame([scenario]*len(grid))
            sweep[target] = grid
            if derived and target in ("lines_added","lines_deleted"):
                sweep[derived] = sweep.lines_added+sweep.lines_deleted
            curve = pd.DataFrame({"value":grid,"probability":service.predict(sweep[MODEL_FEATURES]).failure_probability})
            line = alt.Chart(curve).mark_line(color=ui.FOREST,strokeWidth=2.5,interpolate="step-after" if kind!="rate" else "linear").encode(
                x=alt.X("value:Q",title=insights.label(target)),y=alt.Y("probability:Q",axis=alt.Axis(format="%"),title="Failure probability"),
                tooltip=[alt.Tooltip("value:Q",format=",.2f"),alt.Tooltip("probability:Q",format=".2%")])
            cuts = alt.Chart(pd.DataFrame({"y":[THRESHOLDS["low_upper"],THRESHOLDS["medium_upper"]],"band":["MEDIUM starts","HIGH starts"]})).mark_rule(
                strokeDash=[4,4],color=ui.INK_60).encode(y="y:Q",tooltip=["band"])
            now = alt.Chart(pd.DataFrame({"value":[scenario[target]],"probability":[pred.failure_probability]})).mark_point(
                size=110,filled=True,color=ui.BLACK).encode(x="value:Q",y="probability:Q")
            ui.chart((line+cuts+now).properties(height=250))
            st.caption("Black dot: current scenario. Dashed lines: frozen band cut-offs. Tree models respond in steps.")
    st.subheader("Explain this scenario")
    show_prediction(frame,"whatif:"+hashlib.sha256(frame.to_json().encode()).hexdigest(),"What-if scenario")

elif view=="Predict from CSV":
    ui.header("Batch scoring","Predict from a feature CSV","Supply pre-build features using the template. Empty numeric cells use training medians. Maximum 500 rows and 5 MB.")
    st.download_button("Download feature CSV template",csv_download(features[MODEL_FEATURES].head(3)),
        file_name="feature_template.csv",mime="text/csv",icon=":material/download:")
    uploaded = st.file_uploader("Feature CSV",type=["csv"],key="feature_csv")
    if uploaded is None:
        st.info("Download the template, replace its values, then upload it here.")
    else:
        try:
            content = uploaded.getvalue()
            data,ignored = parse_feature_csv(content,MODEL_FEATURES)
            if ignored:
                st.info("Excluded extra columns: "+", ".join(ignored))
            predictions = service.predict(data)
            table = predictions.copy()
            table.insert(0,"Input row",range(1,len(table)+1))
            with st.container(horizontal=True):
                for band in insights.RISK_ORDER:
                    st.metric(f"{band} rows",int(table.risk_level.eq(band).sum()),border=True)
            st.dataframe(table,hide_index=True,column_config={"failure_probability":st.column_config.NumberColumn("Failure probability",format="percent")})
            number = st.number_input("Input row to explain",min_value=1,max_value=len(data),value=1,step=1,key="upload_row")
            index = int(number)-1
            if not 0<=index<len(data):
                raise ValueError("Select an input row within the uploaded file")
            show_prediction(data.iloc[[index]],f"upload:{service.manifest['model_sha256']}:{hashlib.sha256(content).hexdigest()}:{index}",
                f"Uploaded feature row {index+1}")
            st.download_button("Download batch predictions",csv_download(table),file_name="batch_predictions.csv",mime="text/csv",icon=":material/download:")
        except (ValueError,TypeError) as exc:
            st.error(str(exc))

elif view=="Threshold planner":
    ui.header("Decision support","Threshold planner","See what a different warning threshold would mean for your team: how many alerts you would triage and how many real failures you would catch early.")
    ui.callout("<b>Validation data only.</b> This is a planning aid. The frozen model, its HIGH cut-off and the single held-out test result are unchanged. Adopting a new threshold would need confirmation on a fresh time period.")
    frozen = float(THRESHOLDS["binary_threshold"])
    chosen = st.slider("Warning threshold (failure probability, %)",0.1,40.0,value=round(100*frozen,2),step=0.01,key="tp_threshold")/100
    point = insights.at_threshold(builds,chosen)
    ref = insights.at_threshold(builds,frozen)
    same = abs(chosen-frozen)<0.0005
    m1,m2,m3,m4 = st.columns(4)
    with m1:
        st.metric("Alerts per 100 builds",f"{100*point['alert_rate']:.1f}",delta=None if same else f"{100*(point['alert_rate']-ref['alert_rate']):+.1f} vs frozen",delta_color="off",border=True)
    with m2:
        st.metric("Failures caught early",pct(point["recall"]),delta=None if same else f"{100*(point['recall']-ref['recall']):+.1f} pts vs frozen",delta_color="normal",border=True)
    with m3:
        st.metric("Alert precision",pct(point["precision"]),help="Share of alerts that were real failures",border=True)
    with m4:
        st.metric("False alarms per catch",f"{point['false_alarms']/point['caught']:.1f}" if point["caught"] else "–",border=True)
    sweep = insights.threshold_tradeoff(builds,points=120)
    long = sweep.melt(id_vars="threshold",value_vars=["recall","precision"],var_name="Measure",value_name="Value")
    long["Measure"] = long.Measure.map({"recall":"Failures caught (recall)","precision":"Alert precision"})
    left,right = st.columns([3,2],gap="large")
    with left, st.container(border=True):
        st.subheader("Alerts vs failures caught")
        lines = alt.Chart(long).mark_line(strokeWidth=2.5).encode(
            x=alt.X("threshold:Q",axis=alt.Axis(format="%"),title="Warning threshold"),
            y=alt.Y("Value:Q",axis=alt.Axis(format="%"),title=None),
            color=alt.Color("Measure:N",scale=alt.Scale(domain=["Failures caught (recall)","Alert precision"],range=[ui.FOREST_500,ui.BLACK]),legend=alt.Legend(orient="bottom",title=None)),
            tooltip=[alt.Tooltip("threshold:Q",format=".1%"),"Measure",alt.Tooltip("Value:Q",format=".1%")])
        marks = alt.Chart(pd.DataFrame({"x":[chosen,frozen],"which":["Your threshold","Frozen threshold"]})).mark_rule(strokeWidth=2).encode(
            x="x:Q",strokeDash=alt.StrokeDash("which:N",scale=alt.Scale(domain=["Your threshold","Frozen threshold"],range=[[1,0],[5,4]]),legend=alt.Legend(orient="bottom",title=None,direction="vertical",symbolType="stroke",columns=1)),
            color=alt.value(ui.FOREST),tooltip=["which",alt.Tooltip("x:Q",format=".1%")])
        ui.chart((lines+marks).properties(height=300))
        st.caption("Solid line: your threshold. Dashed line: the frozen threshold used in production.")
    with right:
        with st.container(border=True):
            st.subheader("Your team's week")
            per_day = st.number_input("CI builds per day",min_value=1,max_value=100000,value=60,step=10,key="tp_builds")
            minutes = st.number_input("Minutes to triage one alert",min_value=0.5,max_value=120.0,value=4.0,step=0.5,key="tp_minutes")
            fail_rate = (builds.actual_outcome=="Failed").mean()
            week = 7*per_day
            alerts = week*point["alert_rate"]
            caught = week*fail_rate*(point["recall"] if point["recall"]==point["recall"] else 0)
            false_alarms = max(alerts-caught,0)
            st.divider()
            st.markdown(f"**{alerts:,.0f}** alerts a week")
            st.caption(f"about {alerts*minutes/60:,.1f} hours of triage time")
            st.markdown(f"**{caught:,.0f}** of **{week*fail_rate:,.0f}**")
            st.caption("expected failures flagged early")
            st.markdown(f"**{false_alarms:,.0f}**")
            st.caption("alerts that turn out to be false alarms")
            st.caption(f"Assumes this project's failure rate matches validation ({fail_rate:.1%}). Mandatory checks still run on every build.")

elif view=="Repository insights":
    ui.header("Where it works","Repository insights","Model behaviour per project, and whether its probabilities match what actually happened.")
    minimum = st.slider("Minimum builds per repository",10,500,100,step=10,key="ri_min")
    repos = insights.repository_table(builds,min_builds=minimum)
    usable = repos[repos.Builds.ge(minimum) & repos["Enough data"]]
    if len(usable):
        weighted = np.average(usable["ROC-AUC"],weights=usable.Builds)
        weak = usable[usable["ROC-AUC"]<0.6]
        ui.callout(f"<b>Key finding.</b> Pooled ROC-AUC is high partly because projects differ in base failure rate. "
                   f"Within a single repository the build-weighted ROC-AUC is <b>{weighted:.2f}</b>, and "
                   f"<b>{len(weak)} of {len(usable)}</b> repositories with ≥{minimum} builds rank below 0.60. "
                   "Commit-level signals (file paths, test history) are the clearest next improvement.")
    left,right = st.columns(2,gap="large")
    with left:
        st.subheader("Predicted vs observed by repo")
        shown = repos[repos.Builds.ge(minimum)]
        if shown.empty:
            st.info("No repository has that many validation builds. Lower the minimum.")
        top = float(max(shown[["Observed failure rate","Mean predicted risk"]].max().max(),.05))*1.1 if len(shown) else 1
        diag = alt.Chart(pd.DataFrame({"x":[0,top],"y":[0,top]})).mark_line(strokeDash=[5,4],color=ui.INK_60).encode(x=alt.X("x:Q",title="Mean predicted risk"),y=alt.Y("y:Q",title="Observed failure rate"))
        dots = alt.Chart(shown).mark_circle(opacity=.85,stroke=ui.WHITE,strokeWidth=1).encode(
            x=alt.X("Mean predicted risk:Q",title="Mean predicted risk",axis=alt.Axis(format="%"),scale=alt.Scale(domain=[0,top])),
            y=alt.Y("Observed failure rate:Q",title="Observed failure rate",axis=alt.Axis(format="%"),scale=alt.Scale(domain=[0,top])),
            size=alt.Size("Builds:Q",legend=None,scale=alt.Scale(range=[40,900])),
            color=alt.condition(alt.datum["ROC-AUC"]>=0.6,alt.value(ui.FOREST),alt.value(ui.BLACK)),
            tooltip=["Repository","Builds",alt.Tooltip("Observed failure rate:Q",format=".1%"),
                     alt.Tooltip("Mean predicted risk:Q",format=".1%"),alt.Tooltip("ROC-AUC:Q",format=".2f")])
        if len(shown):
            ui.chart((diag+dots).properties(height=330))
        st.caption("Dot size = builds. Green: within-repo ROC-AUC ≥ 0.60; black: weaker. Dashed line = perfect agreement.")
    with right:
        st.subheader("Calibration (all validation builds)")
        cal = insights.calibration(builds)
        top = float(cal[["predicted","observed"]].max().max())*1.1
        diag = alt.Chart(pd.DataFrame({"x":[0,top],"y":[0,top]})).mark_line(strokeDash=[5,4],color=ui.INK_60).encode(x=alt.X("x:Q",title="Mean predicted probability"),y=alt.Y("y:Q",title="Observed failure rate"))
        line = alt.Chart(cal).mark_line(color=ui.FOREST,strokeWidth=2.5,point=alt.OverlayMarkDef(color=ui.FOREST,size=60,filled=True)).encode(
            x=alt.X("predicted:Q",axis=alt.Axis(format="%"),title="Mean predicted probability",scale=alt.Scale(domain=[0,top])),
            y=alt.Y("observed:Q",axis=alt.Axis(format="%"),title="Observed failure rate",scale=alt.Scale(domain=[0,top])),
            tooltip=["bin","builds",alt.Tooltip("predicted:Q",format=".1%"),alt.Tooltip("observed:Q",format=".1%")])
        ui.chart((diag+line).properties(height=330))
        st.caption("Ten equal-sized groups. Points slightly below the line mean the model slightly over-estimates risk.")
    st.subheader("Repository table")
    pc = st.column_config
    core_cols = ["Repository","Builds","Observed failure rate","Mean predicted risk","High-risk share","Failures caught (HIGH)","ROC-AUC"]
    show_all = st.toggle("Show all columns",value=False,key="ri_show_all")
    table = repos[repos.Builds.ge(minimum)].drop(columns="Enough data")
    st.dataframe(table if show_all else table[core_cols],hide_index=True,width="stretch",column_config={
        "Observed failure rate":pc.NumberColumn(format="percent"),"Mean predicted risk":pc.NumberColumn(format="percent"),
        "High-risk share":pc.ProgressColumn(format="percent",min_value=0,max_value=1),
        "Failures caught (HIGH)":pc.ProgressColumn(format="percent",min_value=0,max_value=1),
        "ROC-AUC":pc.NumberColumn(format="%.2f"),"Average precision":pc.NumberColumn(format="%.3f")})
    st.subheader("When do builds fail? (UTC)")
    week = insights.weekly_pattern(builds)
    ui.chart(alt.Chart(week).mark_rect(cornerRadius=2).encode(
        x=alt.X("hour:O",title="Hour of day (UTC)"),y=alt.Y("Day:N",sort=insights.DAY_NAMES,title=None),
        color=alt.Color("failure_rate:Q",scale=alt.Scale(range=[ui.FOREST_50,ui.FOREST_500,ui.BLACK]),legend=alt.Legend(format="%",title="Failure rate")),
        tooltip=["Day","hour","builds",alt.Tooltip("failure_rate:Q",format=".1%")]).properties(height=230))
    st.caption("Observed outcomes only. Cells with few builds are noisy; hover to see counts.")

elif view=="Global drivers":
    ui.header("Model behaviour","Global drivers","Which signals move the model's scores the most across many builds. Uses the same SHAP explainer as single-build explanations.")
    cached = ROOT/"reports/insights_summary.json"
    drivers = None
    if cached.exists():
        try:
            saved = json.loads(cached.read_text(encoding="utf-8"))
            if saved.get("model_sha256")==service.manifest.get("model_sha256"):
                drivers = pd.DataFrame(saved["global_drivers"]["all"])
                rows = saved["global_drivers"]["rows"]
        except (ValueError,KeyError,TypeError):
            drivers = None
    if drivers is None:
        st.caption("No saved driver summary for this model. Computing uses a seeded sample of validation builds (about 10 s on the real model).")
        if st.button("Compute global drivers",type="primary",key="compute_drivers",icon=":material/insights:"):
            with st.spinner("Explaining a sample of validation builds…"):
                st.session_state.global_drivers = insights.global_drivers(service,features,rows=120)
        if "global_drivers" in st.session_state:
            drivers,rows = st.session_state.global_drivers
    if drivers is not None:
        top = drivers.head(12)
        ui.chart(alt.Chart(top).mark_bar(cornerRadiusEnd=4,height=20).encode(
            x=alt.X("share:Q",axis=alt.Axis(format="%"),title="Share of total score movement"),
            y=alt.Y("label:N",sort="-x",title=None,axis=alt.Axis(labelLimit=280)),
            color=alt.condition(alt.datum.share>=float(top.share.iloc[min(2,len(top)-1)]),alt.value(ui.FOREST),alt.value(ui.FOREST_300)),
            tooltip=["label",alt.Tooltip("share:Q",format=".1%"),alt.Tooltip("mean_abs_effect:Q",format=".4f",title="Mean |effect|")]).properties(height=40*len(top)+30))
        st.caption(f"Mean absolute SHAP contribution over {rows} seeded validation builds. History signals dominate; commit size matters much less.")
        ui.callout("<b>Reading this.</b> History of failure (project, author, recent builds) carries most of the signal. "
                   "That is why a brand-new project or author gets a less reliable estimate, and why file-level history is the natural next feature.")

elif view=="Model results":
    ui.header("Frozen evaluation","Model results","Saved evaluation only. Opening this page does not train a model or re-evaluate the test set.")
    report = service.manifest
    result = report["test"]
    with st.container(horizontal=True):
        st.metric("Failure detection (recall)",f"{result['recall']:.1%}",border=True)
        st.metric("Warning precision",f"{result['precision']:.1%}",border=True)
        st.metric("Average precision",f"{result['average_precision']:.3f}",border=True)
        if "roc_auc" in result:
            st.metric("ROC-AUC",f"{result['roc_auc']:.3f}",border=True)
        st.metric("Test builds",f"{result['rows']:,}",border=True)
    left,right = st.columns([3,2],gap="large")
    with left:
        st.subheader("Validation comparison")
        comparison = pd.DataFrame([{"Candidate":name.replace("_"," "),"Average precision":v["average_precision"],
            "Winner":name==report.get("winner")} for name,v in report["validation_comparison"].items()])
        ui.chart(alt.Chart(comparison).mark_bar(cornerRadiusEnd=4,height=22).encode(
            x=alt.X("Average precision:Q"),y=alt.Y("Candidate:N",sort="-x",title=None,axis=alt.Axis(labelLimit=260)),
            color=alt.condition(alt.datum.Winner,alt.value(ui.FOREST),alt.value(ui.FOREST_300)),
            tooltip=["Candidate",alt.Tooltip("Average precision:Q",format=".4f")]).properties(height=46*len(comparison)+30))
        st.caption("Dark bar: selected model (highest validation average precision). Chosen before the test set was opened.")
    with right:
        tn,fp,fn,tp = result["confusion_matrix_tn_fp_fn_tp"]
        st.subheader("Test outcomes")
        st.caption("At the frozen warning threshold, on the held-out test period.")
        cm = pd.DataFrame({"Actual":["Actually passed","Actually passed","Actually failed","Actually failed"],
            "Predicted":["No warning","Warning","No warning","Warning"],"Builds":[tn,fp,fn,tp],"Good":[True,False,False,True]})
        base = alt.Chart(cm).encode(x=alt.X("Predicted:N",title=None,sort=["No warning","Warning"],axis=alt.Axis(orient="top",labelAngle=0)),y=alt.Y("Actual:N",title=None,sort=["Actually passed","Actually failed"]))
        ui.chart((base.mark_rect(cornerRadius=6).encode(color=alt.condition(alt.datum.Good,alt.value(ui.FOREST),alt.value(ui.FOREST_100)))
            +base.mark_text(font="Space Grotesk",fontSize=20,fontWeight=700).encode(text=alt.Text("Builds:Q",format=","),
                color=alt.condition(alt.datum.Good,alt.value(ui.WHITE),alt.value(ui.BLACK)))).properties(height=230))
    cuts = report["thresholds"]
    st.html(f'<p>{ui.badge("LOW")} below {cuts["low_upper"]:.2%} &nbsp; {ui.badge("MEDIUM")} below {cuts["medium_upper"]:.2%} &nbsp; {ui.badge("HIGH")} at or above {cuts["medium_upper"]:.2%}</p>')
    with st.expander("Dataset coverage and limitations"):
        audit = json.loads((ROOT/"reports/dataset_audit.json").read_text(encoding="utf-8"))
        st.write(f"{audit['raw_rows']:,} source records; {audit['eligible_rows']:,} eligible builds.")
        for item in report["limitations"]:
            st.write("• "+item)
        st.caption("File-level and configuration-change features are unavailable in the training source.")
    st.download_button("Download model evaluation",json.dumps(report,indent=2),file_name="model_evaluation.json",mime="application/json",icon=":material/download:")

elif view=="CI outcome history":
    ui.header("GitHub Actions","Recorded CI outcomes","Persistent history imported from GitHub Actions artifacts. This view does not fetch new runs automatically.")
    try:
        history=ci_outcome_data(ROOT)
        if history.empty:
            st.info("No CI history has been imported yet. See docs/GITHUB_ACTIONS.md for the import command.")
        else:
            include_pending=st.checkbox("Include pending or nonbinary outcomes",value=False,key="include_pending_ci")
            known=history[history.result.isin(["success","failure"])]
            with st.container(horizontal=True):
                st.metric("Recorded CI outcomes",len(known),border=True)
                st.metric("Actual CI failures",int(known.actual_failed.eq(1).sum()),border=True)
            shown=history if include_pending else known
            shown=shown.copy()
            shown["Actual outcome"]=shown.result.map({"success":"Passed","failure":"Failed","cancelled":"Cancelled","skipped":"Skipped"}).fillna("Pending")
            table=shown[["repository","run_id","as_of","probability","risk","Actual outcome"]].rename(columns={
                "repository":"Repository","run_id":"Workflow run","as_of":"Prediction time (UTC)",
                "probability":"Failure probability","risk":"Risk"})
            st.dataframe(table,hide_index=True,column_config={"Failure probability":st.column_config.NumberColumn(format="percent")})
            st.caption("A few recorded runs verify integration, not model accuracy. Download and import new outcome artifacts to refresh this history.")
            st.download_button("Download recorded CI history",csv_download(table),file_name="ci_outcome_history.csv",mime="text/csv",icon=":material/download:")
    except Exception:
        st.error("The local CI history could not be read. Restore or reimport the outcome ledger; no records were changed.")

elif view=="Session history":
    ui.header("This session","Your prediction session","Only builds you analyze are listed. Kept in this browser session (latest 100); download it before closing.")
    history = st.session_state.prediction_history
    if not history:
        st.info("Analyze a historical, simulated or uploaded build to start your session history.")
    else:
        st.dataframe(pd.DataFrame(history),hide_index=True,
            column_config={"failure_probability":st.column_config.NumberColumn("Failure probability",format="percent")})
        with st.container(horizontal=True):
            st.download_button("Download session history",csv_download(pd.DataFrame(history)),file_name="prediction_history.csv",mime="text/csv",icon=":material/download:")
            if st.button("Clear session history",key="clear_history",icon=":material/delete_sweep:"):
                st.session_state.prediction_history = []
                st.session_state.last_explanation = None
                st.rerun()
