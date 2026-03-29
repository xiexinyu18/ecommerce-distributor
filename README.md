# 🛒 电商内容分发工具

一键采集电商商品信息，AI改写文案，智能处理图片，批量发布到抖音/小红书/快手等平台。

## ✨ 功能特性

### 📦 采集模块
- 支持淘宝、天猫、京东、拼多多、1688 商品链接解析
- 批量采集多个商品
- 自动提取：标题、价格、主图、视频、详情图、SKU属性
- 支持Cookie授权，绕过反爬限制

### ✏️ 加工编辑模块
- **AI文案改写**：小红书种草风 / 抖音口播风 / 快手老铁风
- **智能图片处理**：自动裁剪为目标平台尺寸（抖音9:16、小红书3:4等）
- **图片优化**：滤镜、高斯模糊、镜像翻转、色彩增强
- **违禁词检测**：针对不同平台规则高亮提示

### 📢 分发发布模块
- 支持平台：抖音、快手、小红书、视频号
- OAuth2.0授权，安全可靠
- 一键批量发布到多平台
- 定时发布（设置发布时间自动执行）
- 发布状态跟踪（成功/失败/审核中）

### 📊 数据管理
- 商品库管理
- 发布历史记录
- 效果数据统计

## 🚀 快速开始

### 1. 安装依赖

```bash
cd ecommerce-distributor
pip install -r requirements.txt
```

### 2. 配置

编辑 `config/config.yaml`：

```yaml
ai_config:
  api_key: "your-openai-api-key"  # 必填，启用AI改写
  model: "gpt-4o-mini"

platforms:
  douyin:
    api_key: "your-douyin-api-key"
    api_secret: "your-douyin-secret"
    enabled: true
```

### 3. 启动

```bash
python app.py
# 或使用启动脚本
chmod +x start.sh
./start.sh
```

访问 http://localhost:5000

## 📁 项目结构

```
ecommerce-distributor/
├── 采集/                  # 商品采集模块
│   └── collector.py
├── 加工/                  # 内容加工模块
│   ├── text_rewriter.py   # AI文案改写
│   └── image_processor.py # 图片处理
├── 分发/                  # 平台分发模块
│   └── distributor.py
├── 数据管理/              # 数据存储管理
│   └── data_manager.py
├── config/                # 配置文件
│   └── config.yaml
├── templates/             # Web前端模板
├── static/                # 静态资源
├── utils/                 # 工具函数
├── app.py                 # 主程序入口
└── requirements.txt       # Python依赖
```

## 🔧 配置说明

### AI配置

支持多种AI模型：

```yaml
ai_config:
  provider: "openai"  # openai / zhipu / doubao
  api_key: "your-key"
  base_url: "https://api.openai.com/v1"
  model: "gpt-4o-mini"
```

### 平台授权

各平台的OAuth授权需要在开放平台申请：

- **抖音开放平台**：https://open.douyin.com
- **小红书**：需要创作者权限
- **快手**：https://open.kuaishou.com
- **视频号**：需企业微信关联

## ⚠️ 注意事项

1. **反爬风险**：电商平台有反爬机制，建议使用Cookie授权或官方API
2. **平台限制**：部分平台API需要申请权限，可能无法使用全部功能
3. **数据安全**：请妥善保管API Key和Token，不要泄露
4. **内容合规**：发布前请确保内容符合平台社区规范

## 🛠️ 常见问题

### Q: 采集失败怎么办？
A: 尝试提供有效的Cookie，或使用各平台的官方API接口

### Q: AI改写不工作？
A: 检查 `config.yaml` 中的 `ai_config.api_key` 是否正确配置

### Q: 平台授权失败？
A: 确保已在对应开放平台创建应用并获取正确的Client Key

## 📄 License

MIT License
