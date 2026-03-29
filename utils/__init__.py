"""
工具函数模块
"""
import os
import json
import yaml
import hashlib
import re
from datetime import datetime
from pathlib import Path


def load_config(config_path: str = None) -> dict:
    """加载配置文件"""
    if config_path is None:
        config_path = Path(__file__).parent.parent / "config" / "config.yaml"
    
    with open(config_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def ensure_dir(path: str) -> Path:
    """确保目录存在"""
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def generate_id(*args) -> str:
    """生成唯一ID"""
    raw = "_".join(str(a) for a in args) + str(datetime.now().timestamp())
    return hashlib.md5(raw.encode()).hexdigest()[:12]


def sanitize_filename(filename: str) -> str:
    """清理文件名，移除非法字符"""
    # 移除或替换非法字符
    filename = re.sub(r'[<>:"/\\|?*]', '_', filename)
    filename = filename.strip('. ')
    return filename[:100]  # 限制长度


def extract_numbers(text: str) -> list:
    """提取文本中的所有数字"""
    return [float(n) for n in re.findall(r'\d+\.?\d*', text)]


def format_price(price_str: str) -> float:
    """格式化价格字符串为浮点数"""
    numbers = extract_numbers(price_str)
    return numbers[0] if numbers else 0.0


def download_image(url: str, save_path: str, timeout: int = 30) -> bool:
    """下载图片到本地"""
    import requests
    
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36'
        }
        response = requests.get(url, headers=headers, timeout=timeout, stream=True)
        response.raise_for_status()
        
        with open(save_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        return True
    except Exception as e:
        print(f"下载图片失败: {url}, 错误: {e}")
        return False


def get_file_extension(url: str) -> str:
    """从URL获取文件扩展名"""
    path = url.split('?')[0]
    ext = os.path.splitext(path)[1].lower()
    return ext if ext in ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.mp4'] else '.jpg'


def timestamp_to_str(ts: float = None, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """时间戳转字符串"""
    if ts is None:
        dt = datetime.now()
    else:
        dt = datetime.fromtimestamp(ts)
    return dt.strftime(fmt)


def pretty_json(data: dict) -> str:
    """美化JSON输出"""
    return json.dumps(data, ensure_ascii=False, indent=2)
