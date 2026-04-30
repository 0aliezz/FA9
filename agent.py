import sys
import json
import os
import requests
import re
import datetime
import time
import sqlite3
import random
import urllib.parse
from bs4 import BeautifulSoup
import akshare as ak
from dotenv import load_dotenv

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))
os.environ["NO_PROXY"] = "eastmoney.com,sina.com.cn,so.com"

DB_FILE = os.path.join(BASE_DIR, "knowledge.db")

class FinancialResearchAssistant:
    def __init__(self):
        self.API_KEY = os.getenv("DEEPSEEK_API_KEY")
        self.MODEL_URL = "https://api.deepseek.com/v1/chat/completions"
        self.MODEL_NAME = "deepseek-chat"
        self.last_feed_result = ""
        self.init_database()
        self.db = self.load_from_db()

    def init_database(self):
        conn = sqlite3.connect(DB_FILE, timeout=20)
        c = conn.cursor()
        try:
            c.execute("SELECT score FROM analysis_records LIMIT 1")
        except sqlite3.OperationalError:
            c.execute("DROP TABLE IF EXISTS analysis_records")

        c.execute('''CREATE TABLE IF NOT EXISTS core_memory (id INTEGER PRIMARY KEY AUTOINCREMENT, content TEXT NOT NULL, update_time TEXT NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS analysis_records (id INTEGER PRIMARY KEY AUTOINCREMENT, trend TEXT NOT NULL, suggestion TEXT NOT NULL, score INTEGER, riskLevel TEXT, diag_results TEXT, attribution TEXT, riskRadar TEXT, source_name TEXT, create_time TEXT NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS chat_history (id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, answer TEXT NOT NULL, related_record_ids TEXT, create_time TEXT NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, stock TEXT NOT NULL, result TEXT NOT NULL, reason TEXT NOT NULL, note TEXT NOT NULL, create_time TEXT NOT NULL)''')
        conn.commit()
        conn.close()

    def load_from_db(self):
        conn = sqlite3.connect(DB_FILE, timeout=20)
        c = conn.cursor()
        db = {
            "coreMemory": "核心策略：聚焦产业景气度、企业盈利质量与现金流安全边际。",
            "current": {"trend": "待数据接入", "suggestion": "请在工作台输入数据以启动分析", "score": 0, "riskLevel": "未评估", "raw_crawled_data": ""},
            "diag_results": {"dupont": {}, "z_score": "N/A", "summary": "暂无诊断总结，请先输入数据分析。"},
            "attribution": [],
            "riskRadar": [],
            "archive": [],
            "decisions": []
        }
        c.execute("SELECT content FROM core_memory ORDER BY id DESC LIMIT 1")
        core = c.fetchone()
        if core: db["coreMemory"] = core[0]

        c.execute("SELECT * FROM analysis_records ORDER BY id DESC LIMIT 1")
        record = c.fetchone()
        if record:
            try:
                db["current"] = {"trend": record[1], "suggestion": record[2], "score": record[3], "riskLevel": record[4]}
                db["diag_results"] = json.loads(record[5]) if record[5] else {}
                db["attribution"] = json.loads(record[6]) if record[6] else []
                db["riskRadar"] = json.loads(record[7]) if record[7] else []
                
                ext_data = ""
                for a in db["attribution"]:
                    if isinstance(a, dict) and "自动化采集" in a.get("source", ""):
                        ext_data += a.get("content", "") + "\n"
                db["current"]["raw_crawled_data"] = ext_data
            except: pass

        c.execute("SELECT id, create_time, source_name, trend FROM analysis_records ORDER BY id DESC")
        db["archive"] = [{"id": a[0], "time": a[1], "source": a[2], "content": a[3]} for a in c.fetchall()]
        c.execute("SELECT stock, note FROM decisions ORDER BY id DESC")
        db["decisions"] = [{"stock": s, "note": n} for s, n in c.fetchall()]
        conn.close()
        return db

    def save(self): return True

    def _ai_call(self, prompt, system_prompt="你是专业企业运营分析系统。", is_json=False):
        if not self.API_KEY: return ""
        headers = {"Authorization": f"Bearer {self.API_KEY}", "Content-Type": "application/json"}
        payload = {"model": self.MODEL_NAME, "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": prompt}], "temperature": 0.2}
        if is_json: payload["response_format"] = {"type": "json_object"}
        for attempt in range(2):
            try:
                res = requests.post(self.MODEL_URL, headers=headers, json=payload, timeout=120)
                res.raise_for_status()
                content = res.json()["choices"][0]["message"].get("content")
                if not content: return ""
                if is_json: content = re.sub(r'```json|```', '', content).strip()
                return content
            except: time.sleep(1)
        return ""

    def extract_meta(self, text):
        sys_p = """提取文本分析的目标公司及所属行业，并列出该公司在国内市场最直接的 1到3家核心竞争对手。
        【极其严格要求】：如果输入的仅仅是“上升”、“下跌”等毫无意义的普通词汇或碎句，未能体现任何实体公司，请务必严格将 company 字段设为 "未知"！！
        严格输出纯JSON：{"company": "公司名或未知", "industry": "行业名", "competitors": ["竞品1", "竞品2"]}"""
        try:
            return json.loads(self._ai_call(f"文本: {text[:4000]}", system_prompt=sys_p, is_json=True))
        except: return {"company": "未知", "industry": "通用行业", "competitors": []}

    def gather_industry_competitors(self, company, competitors):
        if not company or company in ["未知", "未知公司"] or len(company) < 2:
            return "【系统判定】未检测到明确且有效的企业实体，已自动熔断全网抓取避免数据污染。"
            
        ext_data = ""
        try:
            df = ak.stock_zh_a_spot_em()
            target = df[df['名称'] == company]
            if target.empty and len(company) >= 2:
                matches = df[df['名称'].apply(lambda x: isinstance(x, str) and len(x) >= 2 and x in company)]
                if not matches.empty:
                    target = matches
                else:
                    target = df[df['名称'].str.contains(company, na=False)]
                    
            if not target.empty:
                ext_data += f"[API-量化核心] {target.iloc[0]['名称']} | 现价:{target.iloc[0]['最新价']} | 涨跌幅:{target.iloc[0]['涨跌幅']}% | PE(动):{target.iloc[0]['市盈率-动态']} | PB:{target.iloc[0]['市净率']} | 总市值:{target.iloc[0]['总市值']} | 成交额:{target.iloc[0]['成交额']}\n"
            
            for comp in competitors:
                comp_df = df[df['名称'] == comp]
                if comp_df.empty and len(comp) >= 2:
                    comp_df = df[df['名称'].str.contains(comp, na=False)]
                if not comp_df.empty:
                    ext_data += f"[API-竞品对比] {comp_df.iloc[0]['名称']} | 现价:{comp_df.iloc[0]['最新价']} | 涨跌幅:{comp_df.iloc[0]['涨跌幅']}% | PE(动):{comp_df.iloc[0]['市盈率-动态']} | PB:{comp_df.iloc[0]['市净率']} | 总市值:{comp_df.iloc[0]['总市值']}\n"
        except: pass
        
        headers_pool = [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.1 Safari/605.1.15",
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36"
        ]
        try:
            short_company = company.replace("股份有限公司", "").replace("有限公司", "").replace("股份公司", "").replace("集团", "")
            comp_str = competitors[0] if competitors else "经营"
            
            q_str = short_company if len(short_company) >= 8 else f"{short_company} {comp_str}"
            q = urllib.parse.quote(q_str)
            
            for attempt in range(3):
                time.sleep(random.uniform(1.0, 2.0))
                headers = {
                    "User-Agent": random.choice(headers_pool),
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8"
                }
                res = requests.get(f"https://news.so.com/ns?q={q}", headers=headers, timeout=12)
                
                if res.status_code == 200:
                    soup = BeautifulSoup(res.text, 'html.parser')
                    texts = []
                    seen_titles = set()
                    garbage_words = ["猜你想搜", "总经理毕业于", "相关推荐", "为您推荐", "广告", "搜索结果", "360搜索", "搜一下"]
                    
                    for item in soup.find_all(["li", "div"], class_=re.compile("res-list|result")):
                        h3 = item.find(["h3", "h2"])
                        if not h3: continue
                        t_str = h3.get_text(strip=True)
                        if t_str and len(t_str) > 3 and t_str not in seen_titles:
                            desc_tag = item.find(class_=re.compile("res-desc|res-rich|summary|content"))
                            if desc_tag:
                                content_str = desc_tag.get_text(separator=' ', strip=True)[:350]
                            else:
                                raw_text = item.get_text(separator=' ', strip=True)
                                content_str = raw_text.replace(t_str, '').strip()[:350]
                            
                            if t_str in content_str:
                                content_str = content_str.replace(t_str, '').strip()
                            content_str = re.sub(r'^[:：,，。!！\s]+', '', content_str)
                            
                            if len(content_str) < 15 or any(gw in t_str or gw in content_str for gw in garbage_words):
                                continue
                                
                            seen_titles.add(t_str)
                            texts.append(f"【实时舆情】 {t_str}: {content_str}")
                        
                        total_text_len = sum(len(t) for t in texts)
                        if len(texts) >= 8 or total_text_len >= 1000:
                            break
                    
                    if texts:
                        ext_data += "\n".join(texts)
                        break
        except: pass
        return ext_data if ext_data else "未获取到有效的外部行情与舆情"

    def feed(self, data, source_name="输入文本", force_save=False):
        try:
            meta = self.extract_meta(data)
            company = meta.get("company", "未知")
            
            if company in ["未知", "未知公司", "", "无"] and not force_save:
                return "GARBAGE"
                
            ext_data = self.gather_industry_competitors(company, meta.get("competitors", [])) if company != "未知" else "未检测到有效企业实体，已熔断抓取。"
            combined_data = f"【内部输入资料】\n{data[:8000]}\n\n【外部竞品及行情】\n{ext_data}"

            system_p = """你是顶尖投研引擎。必须综合内部资料与外部抓取的竞品行情进行输出。
            【核心严谨性要求 - 解决 Z-Score 空白问题】：
            如果内部文本没有明确的底层财报绝对值，请允许使用【类 Z-Score 估算模型】。你必须结合【API 抓取到的 PE、PB、总市值】以及【实时舆情】，通过专业量化逻辑推导出一个严谨的估算浮点数（>2.99为健康，1.8-2.99为预警，<1.8为高危）。只要是被确认为有效的企业实体，就必须给出一个基于基本面的合理估算分值，绝不允许偷懒输出 "N/A" 或 0！(仅当输入文本毫无意义且无具体公司时，才输出 "N/A")
            
            输出纯JSON：
            1. trend：基于主观推理的深度研判见解（不少于300字，需包含多维度专业分析、宏观行业与微观基本面的交叉验证，逻辑严密）
            2. suggestion：建议
            3. score: 综合分 (0-100)
            4. riskLevel: 风险 (低/中/高)
            5. dupont：{"ROE":"值/分析", "销售净利率":"值/分析", "资产周转率":"值/分析", "权益乘数":"值/分析"}
            6. z_score：必须是估算出的真实浮点数值 (如 2.85, 1.42) 或 "N/A"
            7. diag_summary：综合诊断总结（不少于250字，需客观评判核心健康度与潜在风险点，体现专家级水准）
            8. attribution：[{"source": "来源", "content": "证据"}]
            9. riskRadar：[{"category": "维度", "score": 分数, "msg": "描述"}]"""
            
            raw_res = self._ai_call(f"数据源：{source_name}\n数据：{combined_data}", system_prompt=system_p, is_json=True)
            if not raw_res: return False
            res_data = json.loads(raw_res)

            if company in ["未知", "未知公司", ""]:
                z_val = "N/A"
                dupont_data = {}
            else:
                try: z_val = float(res_data.get("z_score", 0.0))
                except: z_val = "N/A"
                dupont_data = res_data.get("dupont", {})

            raw_attr = res_data.get("attribution", [])
            attributions = []
            if isinstance(raw_attr, list):
                for a in raw_attr:
                    if isinstance(a, dict): attributions.append(a)
                    else: attributions.append({"source": "系统推演", "content": str(a)})
            elif isinstance(raw_attr, str):
                attributions.append({"source": "系统推演", "content": raw_attr})
                
            attributions.append({"source": "自动化采集(API+爬虫)", "content": ext_data})
            
            if not isinstance(dupont_data, dict):
                dupont_data = {}

            self.db["current"] = {
                "trend": res_data.get("trend", ""), 
                "suggestion": res_data.get("suggestion", ""), 
                "score": res_data.get("score", 70), 
                "riskLevel": res_data.get("riskLevel", "中"),
                "raw_crawled_data": ext_data
            }
            self.db["diag_results"] = {"dupont": dupont_data, "z_score": z_val, "summary": res_data.get("diag_summary", "")}
            self.db["attribution"] = attributions
            self.db["riskRadar"] = res_data.get("riskRadar", []) if isinstance(res_data.get("riskRadar", []), list) else []

            conn = sqlite3.connect(DB_FILE, timeout=20)
            c = conn.cursor()
            c.execute('''INSERT INTO analysis_records (trend, suggestion, score, riskLevel, diag_results, attribution, riskRadar, source_name, create_time) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''', 
                      (self.db["current"]["trend"], self.db["current"]["suggestion"], self.db["current"]["score"], self.db["current"]["riskLevel"], json.dumps(self.db["diag_results"], ensure_ascii=False), json.dumps(self.db["attribution"], ensure_ascii=False), json.dumps(self.db["riskRadar"], ensure_ascii=False), source_name, datetime.datetime.now().strftime("%Y-%m-%d %H:%M")))
            conn.commit()
            conn.close()

            self.db["coreMemory"] = self._ai_call(f"提炼核心策略：{res_data.get('trend')}", system_prompt="100字内核心策略")
            self.db = self.load_from_db()
            self.last_feed_result = "分析完成！大模型深度研判 与 网络爬虫 已双线处理完毕。"
            return True
        except Exception as e:
            print(f"Feed 异常: {e}")
            return False

    def chat(self, query):
        current_time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        
        related = []
        related_text = "无相关历史"

        context = f"""
    核心策略：{self.db['coreMemory']}
    当前研判：{self.db['current']['trend']}
    相关历史分析：{related_text}
    """
        system_p = "你是专业投研决策系统。问题模糊请引导方向；问题清晰请严谨回答。基于全部的历史数据回答，更精准，如遇到新的问题，发挥你的主观能动性高效正确的协助用户讲解。注意不要被无关金融或者投资之外的问题误导。"
        ans = self._ai_call(f"{context}\n问题：{query}", system_prompt=system_p)

        if not ans:
            ans = "系统网络拥堵，请稍后再试"

        record_ids = [str(r[0]) for r in related] if related else []
        related_ids_str = ",".join(record_ids)[:500]

        try:
            conn = sqlite3.connect(DB_FILE)
            c = conn.cursor()
            c.execute('''
            INSERT INTO chat_history (question, answer, related_record_ids, create_time)
            VALUES (?, ?, ?, ?)
            ''', (query, ans, related_ids_str, current_time))
            conn.commit()
        finally:
            conn.close()

        return ans

    def delete_single_record(self, record_id):
        try:
            conn = sqlite3.connect(DB_FILE, timeout=20)
            c = conn.cursor()
            c.execute("DELETE FROM analysis_records WHERE id = ?", (record_id,))
            conn.commit()
            conn.close()
            self.db = self.load_from_db()
            return True
        except: return False
