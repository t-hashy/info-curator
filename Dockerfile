# Python 3.10 をベースにする
FROM python:3.10-slim

# 作業ディレクトリの設定
WORKDIR /app

# ライブラリのインストール
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# コードのコピー
COPY . .

# ポートの開放（Cloud Runは通常8080番を使います）
EXPOSE 8080

# Streamlitの起動コマンド（ここが重要です）
CMD streamlit run app.py --server.port 8080 --server.address 0.0.0.0