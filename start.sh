#!/bin/bash
# 电商内容分发工具 - 启动脚本

# 获取脚本所在目录
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${GREEN}========================================${NC}"
echo -e "${GREEN}   电商内容分发工具 启动中...${NC}"
echo -e "${GREEN}========================================${NC}"

# 检查Python环境
if ! command -v python3 &> /dev/null; then
    echo -e "${RED}错误: 未找到Python3${NC}"
    echo "请先安装Python3"
    exit 1
fi

# 检查依赖
if [ ! -d "venv" ]; then
    echo -e "${YELLOW}首次运行，创建虚拟环境...${NC}"
    python3 -m venv venv
fi

# 激活虚拟环境
source venv/bin/activate

# 安装依赖
echo -e "${YELLOW}检查依赖...${NC}"
pip install -q -r requirements.txt 2>/dev/null || pip install Flask flask-cors requests beautifulsoup4 lxml pillow opencv-python openai pyyaml 2>/dev/null

# 检查配置文件
if [ ! -f "config/config.yaml" ]; then
    echo -e "${RED}错误: 配置文件不存在${NC}"
    echo "请复制 config/config.yaml.example 为 config/config.yaml 并配置"
    exit 1
fi

# 检查AI配置
if ! grep -q "api_key: \"\"" config/config.yaml || grep -q "api_key: ''" config/config.yaml; then
    echo -e "${YELLOW}提示: 请在 config/config.yaml 中配置AI API Key以启用文案改写功能${NC}"
fi

# 创建必要目录
mkdir -p data/images data/cache output

# 启动应用
echo -e "${GREEN}启动服务...${NC}"
echo ""
python3 app.py
