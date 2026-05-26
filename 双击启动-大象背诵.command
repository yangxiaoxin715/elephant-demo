#!/bin/bash
cd "$(dirname "$0")"

# 加载 API Key
if [ -f .env ]; then
  export $(grep -v '^#' .env | xargs)
fi

LOCAL_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo "未知")

echo ""
echo "🐘 大象背诵 正在启动..."
echo "   本机访问：http://localhost:5001"
echo "   iPad 访问：http://$LOCAL_IP:5001"
echo "   关闭此窗口即停止"
echo ""

(sleep 2 && open http://localhost:5001) &

python3 app.py
