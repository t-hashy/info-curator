import os
import json
import datetime
import logging
import requests
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from bs4 import BeautifulSoup
import firebase_admin
from firebase_admin import credentials, firestore
import google.generativeai as genai
from serpapi import GoogleSearch
import functions_framework
import hashlib
import re

# --- 初期設定 ---
if not firebase_admin._apps:
    firebase_admin.initialize_app()
db = firestore.client()

# -- キーワードマネジメントサイト ---
KEYWORDS_MANAGEMENT_URL = "https://curator-admin-201978831048.asia-northeast1.run.app/"

# ★★★ ここを変更しました (gemini-2.5-flash) ★★★
genai.configure(api_key=os.environ.get("GOOGLE_API_KEY"))
model = genai.GenerativeModel('gemini-2.5-flash')

# --- ユーザープロファイル ---
USER_PROFILE_PROMPT = """
あなたは、以下の多面的な背景を持つ「実務家かつ研究者」の専属リサーチャーです。
ユーザーの背景情報を深く理解し、ユーザーにとって真に価値のある専門的・実践的な情報を収集・選別してください。

## ユーザープロファイル
1. **農業実践 (Organic & Natural Farming)**:
    - 手法: 栽培期間中農薬・肥料一切不使用（自然栽培・有機農業）。露地栽培。
    - 品目: カボチャ、ショウガ、タマネギ、ニンジン、ポップコーン。
    - 関心: 土壌微生物、生態系を活用した栽培理論、無肥料栽培のデータ分析。
    - 除外: 一般的な化学肥料農法や初歩的な家庭菜園情報。
2. **データサイエンス & 経営**:
    - 背景: 東大農学部（計量統計学）、データ分析会社起業。
    - 関心: 農業経営のデータ分析、収量予測、因果推論、統計学のビジネス応用。
    - レベル: 学術的・技術的に高度な情報を好む。
3. **教育 & アントレプレナーシップ**:
    - 背景: 高校の探究推進ディレクター。
    - 関心: 探究学習、アントレプレナーシップ教育、教育DX、カリキュラム設計。
4. **地域 & コミュニティ**:
    - 背景: 地域おこし協力隊、地域学生団体。
    - 関心: 小商い、関係人口、マルシェ運営、地方創生の成功事例。
5. **珈琲 (Coffee)**:
    - 事業: 自家焙煎（甘さとコク重視）。
    - 関心: 生豆精製トレンド、焙煎理論、カフェマーケティング。

## タスク
検索キーワードに関連する記事リストから、上記プロファイルに合致する「読むべき記事」を選別し、その内容を要約してください。
"""

@functions_framework.http
def run_curation_batch(request):
    try:
        # 1. キーワード決定
        keyword_doc = get_target_keyword()
        if not keyword_doc: return "No active keywords.", 200
        
        keyword_data = keyword_doc.to_dict()
        keyword_text = keyword_data['query']
        print(f"Target Keyword: {keyword_text}")

        # 2. SerpApi検索
        search_results = search_serpapi(keyword_text)
        
        # 3. 重複排除
        new_articles = filter_new_articles(search_results)
        
        if not new_articles:
            update_keyword_timestamp(keyword_doc.id)
            print(f"No new articles for {keyword_text}")
            return f"No new articles for {keyword_text}", 200

        # 4. スクレイピング
        articles_with_content = scrape_article_contents(new_articles)

        # 5. Gemini処理
        curation_result = process_with_gemini(keyword_text, articles_with_content)

        # 6. 保存とメール通知
        save_and_notify(curation_result, keyword_doc.id, keyword_text)

        # 7. タイムスタンプ更新
        update_keyword_timestamp(keyword_doc.id)

        return "Success", 200

    except Exception as e:
        logging.error(f"Error: {e}")
        return f"Error: {e}", 500

# --- サブ関数 ---
def get_target_keyword():
    docs = db.collection('keywords')\
        .where(filter=firestore.FieldFilter('status', '==', 'active'))\
        .order_by('last_searched_at', direction=firestore.Query.ASCENDING)\
        .limit(1).stream()
    for doc in docs: return doc
    return None

def search_serpapi(query):
    results = []
    try:
        params = {"api_key": os.environ.get("SERPAPI_KEY"), "q": query, "hl": "ja", "gl": "jp", "num": 10, "tbm": "nws", "tbs": "qdr:m"}
        search = GoogleSearch(params)
        for item in search.get_dict().get("news_results", []):
            results.append({"title": item.get("title"), "link": item.get("link"), "source": item.get("source"), "type": "news", "snippet": item.get("snippet", "")})
    except Exception as e: logging.error(f"News Error: {e}")
    return results

def filter_new_articles(results):
    new_items = []
    for item in results:
        doc_id = hashlib.sha256(item['link'].encode()).hexdigest()
        if not db.collection('history').document(doc_id).get().exists:
            item['doc_id'] = doc_id
            new_items.append(item)
    return new_items

def scrape_article_contents(articles):
    headers = {'User-Agent': 'Mozilla/5.0'}
    for article in articles:
        try:
            res = requests.get(article['link'], headers=headers, timeout=5)
            if res.status_code == 200:
                soup = BeautifulSoup(res.content, 'html.parser')
                text = "\n".join([p.get_text()[:200] for p in soup.find_all('p')])
                article['content'] = text[:5000] if text else article['snippet']
            else: article['content'] = article['snippet']
        except: article['content'] = article['snippet']
    return articles

def process_with_gemini(keyword, articles):
    articles_json = json.dumps([{"id": i, "title": a['title'], "content": a['content']} for i, a in enumerate(articles)], ensure_ascii=False)
    
    prompt = f"""
    {USER_PROFILE_PROMPT}
    ## 今回の検索キーワード: {keyword}
    ## 記事リスト: {articles_json}

    上記リストからユーザーに適合する記事を選び、以下のJSONフォーマット**のみ**を出力してください。Markdown記法や説明は不要です。
    {{
        "selected_articles": [
            {{ "original_index": 0, "summary_title": "見出し", "summary_body": "要約", "reason": "理由", "link": "元記事URL" }}
        ],
        "suggested_keywords": [
            {{ "query": "提案キーワード", "reason": "理由" }}
        ]
    }}
    """
    try:
        res = model.generate_content(prompt)
        text = res.text
        json_match = re.search(r'\{.*\}', text, re.DOTALL)
        if json_match:
            return json.loads(json_match.group(0))
        return json.loads(text)
    except Exception as e:
        logging.error(f"Gemini Error: {e}")
        return {"selected_articles": [], "suggested_keywords": []}

def save_and_notify(result, keyword_id, keyword_text):
    if not result.get("selected_articles"): return
    
    mail_body = f"<h2>🔍 新着情報: {keyword_text}</h2><hr>"
    for item in result["selected_articles"]:
        mail_body += f"<h3>{item.get('summary_title')}</h3><p>{item.get('summary_body')}</p><p><em>理由: {item.get('reason')}</em></p><p><a href='{item.get('link')}' target='_blank'>元記事を読む</a></p><hr>"
    
    if result.get("suggested_keywords"):
        kws = ", ".join([k['query'] for k in result['suggested_keywords']])
        mail_body += f"<div style='background:#f0f0f0;padding:10px;'><strong>💡 提案キーワード:</strong> {kws} <p>キーワード管理サイトは<a href='{KEYWORDS_MANAGEMENT_URL}' target='_blank'>こちら</a></p></div>"
        
        for kw in result.get("suggested_keywords", []):
             db.collection('keywords').add({
                'query': kw['query'], 'status': 'pending',
                'created_at': firestore.SERVER_TIMESTAMP, 'source_keyword': keyword_text, 'reason': kw.get('reason', '')
            })

    send_email_notification(keyword_text, mail_body)

def send_email_notification(keyword, html_body):
    gmail_user = os.environ.get("GMAIL_USER")
    gmail_password = os.environ.get("GMAIL_APP_PASSWORD")
    if not gmail_user or not gmail_password: return

    msg = MIMEMultipart()
    msg['From'] = gmail_user
    msg['To'] = gmail_user
    msg['Subject'] = f"【情報収集】{keyword} の新着記事"
    msg.attach(MIMEText(html_body, 'html'))

    try:
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(gmail_user, gmail_password)
        server.send_message(msg)
        server.quit()
        print("Email sent")
    except Exception as e: logging.error(f"Mail Error: {e}")

def update_keyword_timestamp(doc_id):
    db.collection('keywords').document(doc_id).update({
        'last_searched_at': firestore.SERVER_TIMESTAMP
    })