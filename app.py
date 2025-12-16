import streamlit as st
import firebase_admin
from firebase_admin import credentials, firestore
import os
import datetime

# --- 設定 ---
ALLOWED_EMAIL = "t.hashy13@gmail.com"

if not firebase_admin._apps:
    firebase_admin.initialize_app()
db = firestore.client()

def check_auth():
    if "is_logged_in" not in st.session_state: st.session_state["is_logged_in"] = False
    return st.session_state["is_logged_in"]

def login_screen():
    st.title("Admin Login")
    pwd = st.text_input("Password", type="password")
    if st.button("Login"):
        # 環境変数 ADMIN_PASSWORD と照合
        if pwd == os.environ.get("ADMIN_PASSWORD", "admin"):
            st.session_state["is_logged_in"] = True
            st.rerun()
        else: st.error("Invalid password")

def main():
    if not check_auth():
        login_screen()
        return

    st.sidebar.write(f"User: {ALLOWED_EMAIL}")
    if st.sidebar.button("Logout"):
        st.session_state["is_logged_in"] = False
        st.rerun()

    st.title("🌱 情報収集エージェント管理")
    tab1, tab2 = st.tabs(["キーワード管理", "承認待ち"])

    with tab1:
        st.header("稼働中のキーワード")
        with st.form("add"):
            new_kw = st.text_input("新規キーワード")
            if st.form_submit_button("追加") and new_kw:
                db.collection('keywords').add({
                    'query': new_kw, 'status': 'active',
                    'last_searched_at': datetime.datetime.min,
                    'created_at': firestore.SERVER_TIMESTAMP, 'source': 'manual'
                })
                st.success("追加しました")
                st.rerun()
        
        st.divider()
        docs = db.collection('keywords').where(filter=firestore.FieldFilter('status', '==', 'active')).stream()
        for doc in docs:
            d = doc.to_dict()
            c1, c2 = st.columns([4, 1])
            with c1: st.subheader(d.get('query'))
            with c2:
                if st.button("削除", key=doc.id):
                    db.collection('keywords').document(doc.id).update({'status': 'deleted'})
                    st.rerun()

    with tab2:
        st.header("AIからの提案")
        docs = db.collection('keywords').where(filter=firestore.FieldFilter('status', '==', 'pending')).stream()
        found = False
        for doc in docs:
            found = True
            d = doc.to_dict()
            st.info(f"提案: {d.get('query')} (理由: {d.get('reason')})")
            c1, c2 = st.columns(2)
            with c1:
                if st.button("承認", key=f"ok_{doc.id}"):
                    db.collection('keywords').document(doc.id).update({'status': 'active'})
                    st.rerun()
            with c2:
                if st.button("却下", key=f"ng_{doc.id}"):
                    db.collection('keywords').document(doc.id).update({'status': 'rejected'})
                    st.rerun()
        if not found: st.write("承認待ちなし")

if __name__ == "__main__":
    main()