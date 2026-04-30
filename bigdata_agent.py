import sys
import json
import os
import re
import time
import random
import datetime
import sqlite3
import requests
import hashlib
import urllib.parse
from bs4 import BeautifulSoup
import akshare as ak
from dotenv import load_dotenv

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BASE_DIR, ".env"))

DB_FILE = os.path.join(BASE_DIR, "bigdata_knowledge.db")
os.environ["NO_PROXY"] = "eastmoney.com,sina.com.cn,so.com"

CATEGORY_MAP = {
    "财务趋势": ["营收", "利润", "毛利率", "现金流", "资产负债", "费用"],
    "业务趋势": ["销量", "产能", "市占率", "渠道", "项目进展"],
    "市场环境": ["行业政策", "供需变化", "价格趋势", "竞争格局"],
    "经营状况": ["重大事项", "风险提示", "战略调整", "合规情况"]
}

TREND_TYPES = ["上升", "下降", "平稳", "波动", "无"]

class BigDataAgent:
    def __init__(self):
        self.api_key = os.getenv("DEEPSEEK_API_KEY")
        self.model_url = "https://api.deepseek.com/v1/chat/completions"
        self.model_name = "deepseek-chat"
        self.init_database()
        self.last_feed_info = ""

    def init_database(self):
        conn = sqlite3.connect(DB_FILE, timeout=20)
        c = conn.cursor()
        c.execute('''CREATE TABLE IF NOT EXISTS categories (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS companies (id INTEGER PRIMARY KEY AUTOINCREMENT, category_id INTEGER, name TEXT NOT NULL, UNIQUE(category_id, name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS dimensions (id INTEGER PRIMARY KEY AUTOINCREMENT, company_id INTEGER, name TEXT NOT NULL, UNIQUE(company_id, name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS trends (id INTEGER PRIMARY KEY AUTOINCREMENT, dimension_id INTEGER, name TEXT NOT NULL, UNIQUE(dimension_id, name))''')
        c.execute('''CREATE TABLE IF NOT EXISTS details (id INTEGER PRIMARY KEY AUTOINCREMENT, trend_id INTEGER, content TEXT NOT NULL, hash TEXT UNIQUE NOT NULL, create_time TEXT)''')
        
        try:
            c.execute("SELECT hash FROM details LIMIT 1")
        except sqlite3.OperationalError:
            try: c.execute("ALTER TABLE details ADD COLUMN hash TEXT UNIQUE")
            except: pass

        conn.commit()
        conn.close()

    def _ai_call(self, prompt, system_prompt="", is_json=False):
        if not self.api_key:
            self.last_feed_info = "错误：未配置DEEPSEEK_API_KEY"
            return ""
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt}
            ],
            "temperature": 0.1
        }
        if is_json: payload["response_format"] = {"type": "json_object"}
        try:
            res = requests.post(self.model_url, headers=headers, json=payload, timeout=90)
            res.raise_for_status()
            content = res.json()["choices"][0]["message"]["content"]
            if is_json: content = re.sub(r'```json|```', '', content).strip()
            return content
        except Exception as e:
            self.last_feed_info = f"API调用失败：{str(e)}"
            return ""

    def extract_full_struct(self, text):
        sys_prompt = f"""
        你是企业情报结构化引擎，把下面的文本按【大类→公司→细分维度】拆分：
        1. 大类（行业）：如房地产、燃气、科技
        2. 公司：具体企业名称
        3. 细分维度：财务趋势/业务趋势/市场环境/经营状况（四选一）
        4. 趋势：上升/下降/平稳/波动/无
        5. 信息：保留完整关键内容

        输出JSON格式：
        {{
            "industry": "大类（行业）",
            "company": "公司名",
            "competitors": ["竞品1"],
            "data": [
                {{
                    "dimension": "财务趋势",
                    "trend": "下降",
                    "info": "关键信息，保留完整数据"
                }}
            ]
        }}
        要求：过滤免责声明等无效信息，只保留业务干货。如果没有明确具体的公司名称，company 字段严格返回 "未知企业"。
        """
        try:
            ai_response = self._ai_call(text[:10000], sys_prompt, is_json=True)
            if not ai_response: return self._default_struct(text)
            struct = json.loads(ai_response)
            struct["industry"] = struct.get("industry", "通用行业")
            struct["company"] = struct.get("company", "未知企业")
            struct["data"] = struct.get("data", [])
            if not struct["data"]: struct["data"] = [{"dimension": "财务趋势", "trend": "无", "info": text[:100]}]
            return struct
        except:
            return self._default_struct(text)

    def _default_struct(self, text):
        return {"industry": "通用行业", "company": "未知企业", "data": [{"dimension": "财务趋势", "trend": "无", "info": text[:100]}]}

    def gather_external_data(self, company, competitors):
        if not company or company == "未知企业" or len(company) < 2: return ""
        ext_data = ""
        try:
            df = ak.stock_zh_a_spot_em()
            for comp in competitors:
                comp_df = df[df['名称'] == comp]
                if comp_df.empty and len(comp) >= 2:
                    comp_df = df[df['名称'].str.contains(comp, na=False)]
                if not comp_df.empty:
                    ext_data += f"[API] 竞品 {comp_df.iloc[0]['名称']} 现价:{comp_df.iloc[0]['最新价']} 涨跌幅:{comp_df.iloc[0]['涨跌幅']}%\n"
        except: pass
        
        headers_pool = [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.1 Safari/605.1.15"
        ]
        try:
            comp_str = " ".join(competitors[:2]) if competitors else "经营动态"
            q = urllib.parse.quote(f"{company} {comp_str}")
            
            for attempt in range(3):
                time.sleep(random.uniform(1.0, 2.0))
                headers = {"User-Agent": random.choice(headers_pool), "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8"}
                res = requests.get(f"https://news.so.com/ns?q={q}", headers=headers, timeout=12)
                if res.status_code == 200:
                    soup = BeautifulSoup(res.text, 'html.parser')
                    seen_titles = set()
                    garbage_words = ["猜你想搜", "总经理毕业于", "相关推荐", "为您推荐", "广告", "搜索结果", "360搜索", "搜一下"]
                    ext_texts = []
                    
                    for item in soup.find_all(["li", "div"], class_=re.compile("res-list|result")):
                        h3 = item.find(["h3", "h2"])
                        if not h3: continue
                        t_str = h3.get_text(strip=True)
                        if t_str and len(t_str) > 3 and t_str not in seen_titles:
                            desc_tag = item.find(class_=re.compile("res-desc|res-rich|summary|content"))
                            content_str = desc_tag.get_text(separator=' ', strip=True)[:350] if desc_tag else item.get_text(separator=' ', strip=True).replace(t_str, '').strip()[:350]
                            if t_str in content_str: content_str = content_str.replace(t_str, '').strip()
                            content_str = re.sub(r'^[:：,，。!！\s]+', '', content_str)
                            
                            if len(content_str) < 15 or any(gw in t_str or gw in content_str for gw in garbage_words): continue
                            
                            seen_titles.add(t_str)
                            ext_texts.append(f"【舆情】 {t_str}: {content_str}")
                            if sum(len(t) for t in ext_texts) >= 1000 or len(ext_texts) >= 8: break
                    if ext_texts:
                        ext_data += "\n".join(ext_texts)
                        break
        except: pass
        return ext_data

    def feed_bigdata(self, data, source_name="用户投喂", force_save=False):
        try:
            if not data.strip(): return False
            
            struct = self.extract_full_struct(data)
            industry = struct["industry"]
            company = struct["company"]
            records = struct.get("data", [])

            if not force_save and company == "未知企业":
                has_keyword = any(kw in data for cat in CATEGORY_MAP.keys() for kw in cat)
                if not has_keyword:
                    self.last_feed_info = "拦截：无有效企业实体关键词"
                    return "GARBAGE"

            ext_data = self.gather_external_data(company, struct.get("competitors", []))
            if ext_data:
                for line in ext_data.split('\n'):
                    if line.strip():
                        records.append({"dimension": "市场环境", "trend": "波动", "info": line.strip()})

            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            conn = sqlite3.connect(DB_FILE)
            c = conn.cursor()

            c.execute("INSERT OR IGNORE INTO categories (name) VALUES (?)", (industry,))
            category_id = c.execute("SELECT id FROM categories WHERE name=?", (industry,)).fetchone()[0]

            c.execute("INSERT OR IGNORE INTO companies (category_id, name) VALUES (?,?)", (category_id, company))
            company_id = c.execute("SELECT id FROM companies WHERE category_id=? AND name=?", (category_id, company)).fetchone()[0]

            saved_count, updated_count = 0, 0
            
            for rec in records:
                dimension = rec.get("dimension", "财务趋势")
                trend = rec.get("trend", "无")
                info = rec.get("info", "").strip()

                if not info or len(info) < 5: continue
                if dimension not in CATEGORY_MAP: dimension = "财务趋势"
                if trend not in TREND_TYPES: trend = "无"

                c.execute("INSERT OR IGNORE INTO dimensions (company_id, name) VALUES (?,?)", (company_id, dimension))
                dim_id = c.execute("SELECT id FROM dimensions WHERE company_id=? AND name=?", (company_id, dimension)).fetchone()[0]

                c.execute("INSERT OR IGNORE INTO trends (dimension_id, name) VALUES (?,?)", (dim_id, trend))
                trend_id = c.execute("SELECT id FROM trends WHERE dimension_id=? AND name=?", (dim_id, trend)).fetchone()[0]

                clean_info = re.sub(r'[^\w]', '', info)
                if not clean_info: continue
                
                h = hashlib.md5(clean_info.encode("utf-8")).hexdigest()
                
                c.execute("SELECT id FROM details WHERE hash=?", (h,))
                existing = c.fetchone()
                
                if existing:
                    c.execute("UPDATE details SET content=?, create_time=? WHERE id=?", (info, now, existing[0]))
                    updated_count += 1
                else:
                    c.execute("SELECT id, content FROM details WHERE trend_id=?", (trend_id,))
                    existing_records = c.fetchall()
                    is_substring_match = False
                    
                    for eid, econtent in existing_records:
                        clean_exist = re.sub(r'[^\w]', '', econtent)
                        if not clean_exist: continue
                        
                        if clean_exist in clean_info:
                            c.execute("UPDATE details SET content=?, create_time=?, hash=? WHERE id=?", (info, now, h, eid))
                            updated_count += 1
                            is_substring_match = True
                            break
                        elif clean_info in clean_exist:
                            is_substring_match = True
                            break
                            
                    if not is_substring_match:
                        try:
                            c.execute('INSERT INTO details (trend_id, content, hash, create_time) VALUES (?,?,?,?)', (trend_id, info, h, now))
                            saved_count += 1
                        except sqlite3.IntegrityError:
                            pass 

            conn.commit()
            conn.close()
            
            self.last_feed_info = f"入库完成：【{industry}】→ {company}。新增 {saved_count} 条，智能覆写更新 {updated_count} 条。"
            return True
        except Exception as e:
            self.last_feed_info = f"入库失败：{str(e)}"
            return False

    def get_tree(self):
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        tree = []
        try:
            categories = c.execute("SELECT id, name FROM categories").fetchall()
            for cat_id, cat_name in categories:
                cat_node = {"name": cat_name, "children": []}
                companies = c.execute("SELECT id, name FROM companies WHERE category_id=?", (cat_id,)).fetchall()
                for comp_id, comp_name in companies:
                    comp_node = {"name": comp_name, "children": []}
                    dimensions = c.execute("SELECT id, name FROM dimensions WHERE company_id=?", (comp_id,)).fetchall()
                    for dim_id, dim_name in dimensions:
                        dim_node = {"name": dim_name, "children": []}
                        trends = c.execute("SELECT id, name FROM trends WHERE dimension_id=?", (dim_id,)).fetchall()
                        for t_id, t_name in trends:
                            trend_node = {"name": t_name, "children": []}
                            details = c.execute("SELECT content FROM details WHERE trend_id=?", (t_id,)).fetchall()
                            for content, in details:
                                trend_node["children"].append({"name": content})
                            dim_node["children"].append(trend_node)
                        comp_node["children"].append(dim_node)
                    cat_node["children"].append(comp_node)
                tree.append(cat_node)
        except sqlite3.OperationalError: pass
        conn.close()
        return tree

    def get_all_domains(self):
        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        try: res = [r[0] for r in c.execute("SELECT name FROM categories").fetchall()]
        except sqlite3.OperationalError: res = []
        conn.close()
        return res if res else ["暂无"]

    def query(self, domain, keyword, limit=15):
        try:
            conn = sqlite3.connect(DB_FILE)
            c = conn.cursor()
            kw = f"%{keyword}%"
            if domain == "暂无" or not domain:
                rows = c.execute('''
                    SELECT c.name, co.name, d.name, t.name, dt.content 
                    FROM categories c JOIN companies co ON c.id = co.category_id JOIN dimensions d ON co.id = d.company_id JOIN trends t ON d.id = t.dimension_id JOIN details dt ON t.id = dt.trend_id
                    WHERE dt.content LIKE ? OR d.name LIKE ? OR t.name LIKE ? OR co.name LIKE ? LIMIT ?
                ''', (kw, kw, kw, kw, limit)).fetchall()
            else:
                rows = c.execute('''
                    SELECT c.name, co.name, d.name, t.name, dt.content 
                    FROM categories c JOIN companies co ON c.id = co.category_id JOIN dimensions d ON co.id = d.company_id JOIN trends t ON d.id = t.dimension_id JOIN details dt ON t.id = dt.trend_id
                    WHERE c.name LIKE ? AND (dt.content LIKE ? OR d.name LIKE ? OR t.name LIKE ? OR co.name LIKE ?) LIMIT ?
                ''', (f"%{domain}%", kw, kw, kw, kw, limit)).fetchall()
            conn.close()
            return [{"主题": f"{r[0]} → {r[1]} [{r[2]} → {r[3]}]", "细粒度信息": r[4]} for r in rows]
        except Exception: return []

    def search_all_domains(self, keyword, limit=5):
        return self.query("", keyword, limit=limit)
