import streamlit as st
import time
import pdfplumber
import pandas as pd
from datetime import datetime
from agent import FinancialResearchAssistant
from bigdata_agent import BigDataAgent
from dotenv import load_dotenv
from regulator_agent import RegulatorySupervisorAgent
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
import io
import sys
import os

# === 1. 桌面端打包路径兼容性微调 ===
if getattr(sys, 'frozen', False):
    # 如果是打包后的可执行文件，路径指向 .exe 所在目录
    BASE_DIR = os.path.dirname(sys.executable)
else:
    # 正常 Python 运行环境
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 加载 .env 配置文件
load_dotenv(os.path.join(BASE_DIR, ".env"))

# === 2. 页面配置与原生化 UI 样式注入 ===
st.set_page_config(page_title="智能体赋能投研决策系统", layout="wide", initial_sidebar_state="collapsed")

st.markdown("""
<style>
    /* 基础背景与卡片样式 */
    .stApp { background-color: #f8fafc; }
    .classify-box {background:white; padding:18px; border-radius:12px; margin-bottom:10px; border-left:4px solid #2563eb;}
    .topic-tag {background:#e6f0ff; color:#005fcc; padding:4px 10px; border-radius:6px; font-size:0.85em; margin:3px; display:inline-block;}
    .diag-card { background: white; padding: 20px; border-radius: 15px; border-left: 5px solid #4f46e5; box-shadow: 0 2px 4px rgba(0,0,0,0.05);}
    
    /* 隐藏顶部工具栏 (Deploy 按钮及三个点菜单) */
    [data-testid="stHeader"] {
        display: none !important;
    }
    /* 隐藏底部 Streamlit 水印 */
    footer {
        display: none !important;
    }
    /* 隐藏运行状态小部件 */
    [data-testid="stStatusWidget"] {
        display: none !important;
    }
</style>
""", unsafe_allow_html=True)

# === 3. 智能体实例化与状态管理 ===
if "agent" not in st.session_state: st.session_state.agent = FinancialResearchAssistant()
if "bigdata_agent" not in st.session_state: st.session_state.bigdata_agent = BigDataAgent()
if "regulator_agent" not in st.session_state: st.session_state.regulator_agent = RegulatorySupervisorAgent()
if "msgs" not in st.session_state: st.session_state.msgs = []

ai = st.session_state.agent
big_agent = st.session_state.bigdata_agent
regulator_agent = st.session_state.regulator_agent

st.title("企业运营分析与决策支持系统")
st.caption("2026年中国大学生计算机设计大赛参赛作品")
st.caption("我们的系统宗旨——可信  精准  高效")

tabs = st.tabs(["工作台", "运营诊断", "智能问数", "历史档案", "大数据知识库", "二次监管校验"])

# ====== TAB 1: 工作台 ======
with tabs[0]:
    c_in, c_out = st.columns([1, 2], gap="large")
    with c_in:
        st.subheader("多源数据整合")
        text_input = st.text_area("文本输入", height=150, placeholder="在此粘贴财报或文本...")
        file_uploader = st.file_uploader("上传 PDF/Excel 证据源", type=["pdf", "xlsx"], help="支持自动解析PDF并同步到大数据知识库")
        
        force_save = st.checkbox("关闭智能防污染拦截 (允许强制分析无关词汇)", value=False)
        
        if st.button("执行归因分析与研判", use_container_width=True, type="primary"):
            progress_bar = st.progress(0)
            status_text = st.empty()
            try:
                progress_bar.progress(10)
                source_meta, combined_data = "纯文本", text_input.strip()
                if file_uploader:
                    source_meta = file_uploader.name
                    status_text.text("正在解析文件...")
                    if file_uploader.type == "application/pdf":
                        with pdfplumber.open(file_uploader) as pdf:
                            combined_data += "\n" + "\n".join([p.extract_text() or "" for p in pdf.pages])
                    else: combined_data += "\n" + pd.read_excel(file_uploader).to_string()
                    progress_bar.progress(30)
                
                if not combined_data: st.stop()
                
                st.session_state.last_raw_input = combined_data
                status_text.text("智能体与爬虫双线工作中...")
                progress_bar.progress(60)
                
                feed_status = ai.feed(combined_data, source_name=source_meta, force_save=force_save)
                
                if feed_status == "GARBAGE":
                    progress_bar.empty()
                    status_text.empty()
                    st.warning("系统拦截提示：检测到内容与企业业务无关。")
                    st.stop()
                elif feed_status == True:
                    progress_bar.progress(85)
                    big_agent.feed_bigdata(combined_data, source_name=source_meta, force_save=force_save)
                    progress_bar.progress(100)
                    st.success(ai.last_feed_result)
                    st.rerun()
                else: raise Exception("分析异常")
            except Exception as e: st.error(f"出错: {e}")

    with c_out:
        st.subheader("趋势研判与来源核验")
        cur = ai.db.get("current", {})
        trend = cur.get("trend", "")
        raw_crawled = cur.get("raw_crawled_data", "")

        if trend and trend != "待数据接入":
            st.markdown("#### 爬虫原生数据 (客观抓取与API)")
            if raw_crawled:
                display_crawled = raw_crawled[:450] + "...\n\n*(核心内容摘要)*" if len(raw_crawled) > 450 else raw_crawled
            else:
                display_crawled = "未触发外部网络抓取。"
            st.write(display_crawled)
            
            st.markdown("#### 智能体深度研判 (主观推理)")
            st.info(f"{trend}")
            
            with st.expander("查看底层归因逻辑链"):
                for idx, attr in enumerate(ai.db.get("attribution", []), 1):
                    if isinstance(attr, dict):
                        st.markdown(f"**依据 {idx}**：{attr.get('source')}")
                        st.write(attr.get("content"))
        else: st.info("等待接入数据...")

# ====== TAB 2: 运营诊断 ======
with tabs[1]:
    st.subheader("适配领域特性的评估体系")
    diag_results = ai.db.get("diag_results", {})
    dupont_dict = diag_results.get("dupont", {})
    current = ai.db.get("current", {})

    if dupont_dict or diag_results.get("z_score") != "N/A":
        col_dupont, col_zscore = st.columns(2)
        with col_dupont:
            st.markdown("<div class='diag-card'><h4>杜邦分析法 (全指标矩阵)</h4>", unsafe_allow_html=True)
            if isinstance(dupont_dict, dict) and dupont_dict:
                st.table(pd.DataFrame(list(dupont_dict.items()), columns=["指标", "分析"]))
            st.markdown("</div>", unsafe_allow_html=True)
        with col_zscore:
            st.markdown("<div class='diag-card'><h4>📉 Z-Score 风险模型</h4>", unsafe_allow_html=True)
            try:
                score_float = float(diag_results.get("z_score", 0))
                level = "🟢 健康" if score_float > 2.99 else ("🟡 预警" if score_float > 1.8 else "🔴 高危")
                st.metric("动态风险分值", f"{score_float:.2f}", delta=level)
                st.progress(min(max(score_float/5, 0.0), 1.0))
            except: st.metric("风险分值", "数据不足")
            st.markdown("</div>", unsafe_allow_html=True)
        
        st.info(diag_results.get("summary", "暂无总结"))

# ====== TAB 3: 智能问数 ======
with tabs[2]:
    st.subheader("跨模态对话投研引擎")
    for msg in st.session_state.msgs: st.chat_message(msg["role"]).write(msg["content"])
    if prompt := st.chat_input("请输入您的问题..."):
        st.session_state.msgs.append({"role": "user", "content": prompt})
        st.chat_message("user").write(prompt)
        with st.spinner("思考中..."):
            ans = ai.chat(prompt)
            st.chat_message("assistant").write(ans)
            st.session_state.msgs.append({"role": "assistant", "content": ans})

# ====== TAB 4: 历史档案 ======
with tabs[3]:
    st.subheader("历史精简记忆")
    for item in reversed(ai.db.get("archive", [])):
        with st.expander(f"记录 | {item.get('time')} | {item.get('source')}"):
            st.write(item.get("content"))

# ====== TAB 5: 大数据知识库 ======
with tabs[4]:
    st.header("大数据分级存储系统")
    c_in, c_show = st.columns([1, 2])
    with c_in:
        txt = st.text_area("文本投喂", height=150)
        uploaded_bigdata = st.file_uploader("上传 PDF / Excel", type=["pdf", "xlsx"], key="bd_up")
        if st.button("执行自动分级与抓取", type="primary", use_container_width=True):
            content = txt
            if uploaded_bigdata and uploaded_bigdata.type == "application/pdf":
                with pdfplumber.open(uploaded_bigdata) as pdf:
                    content += "\n" + "\n".join([p.extract_text() or "" for p in pdf.pages])
            big_agent.feed_bigdata(content)
            st.success("入库完成")
            st.rerun()

    with c_show:
        st.subheader("知识库分级结构")
        tree_data = big_agent.get_tree()
        def render_tree(node, level=0):
            with st.expander(f"{' ' * level}▸ {node['name']}"):
                for child in node.get("children", []):
                    if "children" in child: render_tree(child, level + 1)
                    else: st.write(f"{' ' * (level + 1)}• {child['name']}")
        for root in tree_data: render_tree(root)

# ====== TAB 6: 二次监管校验 ======
with tabs[5]:
    st.header("宏观审计与二次学术审查")
    cur = ai.db.get("current", {})
    if st.button("启动独立监管审计", use_container_width=True, type="primary"):
        if not cur.get("trend"): st.warning("请先在工作台分析。")
        else:
            with st.spinner("执行二次学术验算..."):
                raw_in = st.session_state.get("last_raw_input", "")
                ext_data = "".join([a.get('content', '') for a in ai.db.get("attribution", []) if "自动化" in str(a)])
                regulator_agent.supervise(raw_in, cur, external_data=ext_data)
                st.success("审计完成")

    report = regulator_agent.get_report()
    if report:
        c1, c2 = st.columns(2)
        c1.metric("学术置信度", f"{report.get('confidence')}%")
        c2.metric("一致性得分", f"{report.get('consistency_rate')}%")
        st.write(report.get("academic_calc"))
