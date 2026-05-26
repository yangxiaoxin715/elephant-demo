#!/bin/bash
# 大象背诵 · 一键启动

cd "$(dirname "$0")"

# 加载 API Key
if [ -f .env ]; then
  export $(grep -v '^#' .env | xargs)
fi

# 自动打开浏览器（3秒后）
(sleep 3 && open http://localhost:5001) &

LOCAL_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "未知")

echo ""
echo "🐘 大象背诵 正在启动..."
echo "   本机访问：http://localhost:5001"
echo "   iPad 访问：http://$LOCAL_IP:5001"
echo "   关闭窗口按 Ctrl+C"
echo ""

python3 app.py
