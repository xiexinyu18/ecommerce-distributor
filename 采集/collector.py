"""
电商平台商品信息采集模块
支持：淘宝、天猫、京东、拼多多、1688
"""
import os
import re
import json
import time
import requests
from urllib.parse import urlparse, parse_qs
from bs4 import BeautifulSoup
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field, asdict
from typing import List, Optional, Dict
from .config import PlatformConfig
from ..utils import download_image, get_file_extension, generate_id, format_price


@dataclass
class ProductInfo:
    """商品信息数据类"""
    platform: str = ""           # 平台名称
    product_id: str = ""          # 商品ID
    title: str = ""               # 商品标题
    price: float = 0.0            # 价格
    original_price: float = 0.0  # 原价
    main_images: List[str] = field(default_factory=list)   # 主图列表
    video_url: str = ""           # 主图视频
    detail_images: List[str] = field(default_factory=list) # 详情图
    sku_info: List[Dict] = field(default_factory=list)     # SKU规格
    description: str = ""         # 商品描述
    shop_name: str = ""           # 店铺名称
    shop_id: str = ""             # 店铺ID
    category: str = ""            # 商品类目
    sales_count: str = ""         # 销量
    location: str = ""            # 发货地
    collect_time: str = ""        # 采集时间
    source_url: str = ""          # 原始链接


class ProductCollector:
    """商品采集器"""
    
    # 各平台的解析配置
    PLATFORM_CONFIGS = {
        'taobao': {
            'name': '淘宝',
            'patterns': [
                r'item\.taobao\.com/item\.htm\?id=(\d+)',
                r'world\.taobao\.com/product/[\w-]+-(\d+)\.htm'
            ],
            'api': 'taobao'
        },
        'tmall': {
            'name': '天猫',
            'patterns': [
                r'detail\.tmall\.com/item\.htm\?id=(\d+)',
                r'[\w-]+\.tmall\.com/item\.htm\?id=(\d+)'
            ],
            'api': 'tmall'
        },
        'jd': {
            'name': '京东',
            'patterns': [
                r'item\.jd\.com/(\d+)\.html',
                r'item\.jd\.hk/(\d+)\.html'
            ],
            'api': 'jd'
        },
        'pdd': {
            'name': '拼多多',
            'patterns': [
                r'(mobile\.yangkeduo\.com|you\.gduwk\.com)/goods\.html\?goods_id=(\d+)',
                r'pdd\.ddx\.cc/goods\.html\?goods_id=(\d+)'
            ],
            'api': 'pdd'
        },
        '1688': {
            'name': '1688',
            'patterns': [
                r'detail\.1688\.com/offer/(\d+)\.html'
            ],
            'api': '1688'
        }
    }
    
    def __init__(self, config: PlatformConfig = None):
        self.config = config or PlatformConfig()
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Accept-Encoding': 'gzip, deflate, br',
            'Connection': 'keep-alive',
        })
    
    def detect_platform(self, url: str) -> Optional[str]:
        """检测URL所属平台"""
        for platform, config in self.PLATFORM_CONFIGS.items():
            for pattern in config['patterns']:
                if re.search(pattern, url):
                    return platform
        return None
    
    def parse_product_id(self, url: str, platform: str) -> str:
        """从URL解析商品ID"""
        for pattern in self.PLATFORM_CONFIGS[platform]['patterns']:
            match = re.search(pattern, url)
            if match:
                return match.group(1) if match.lastindex else match.group(0)
        return ""
    
    def collect(self, url: str, cookies: str = None) -> Optional[ProductInfo]:
        """采集单个商品信息"""
        platform = self.detect_platform(url)
        if not platform:
            raise ValueError(f"不支持的平台或无效链接: {url}")
        
        # 根据平台选择解析方法
        parser_method = f'_parse_{platform}'
        if hasattr(self, parser_method):
            product = getattr(self, parser_method)(url, cookies)
            if product:
                product.collect_time = time.strftime('%Y-%m-%d %H:%M:%S')
                product.source_url = url
            return product
        else:
            # 使用通用解析方法
            return self._parse_generic(url, platform, cookies)
    
    def _parse_taobao(self, url: str, cookies: str = None) -> Optional[ProductInfo]:
        """解析淘宝商品"""
        product_id = self.parse_product_id(url, 'taobao')
        
        # 更新headers
        headers = dict(self.session.headers)
        if cookies:
            headers['Cookie'] = cookies
        
        try:
            response = self.session.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            
            # 尝试从页面提取数据
            soup = BeautifulSoup(response.text, 'lxml')
            
            # 方法1: 从script标签提取JSON数据
            product_data = self._extract_taobao_data(response.text)
            
            if product_data:
                return self._build_product_info('taobao', product_id, product_data)
            
            # 方法2: 从DOM提取
            return self._parse_taobao_dom(soup, product_id)
            
        except Exception as e:
            print(f"淘宝解析失败: {e}")
            return None
    
    def _extract_taobao_data(self, html: str) -> dict:
        """从淘宝页面HTML中提取商品JSON数据"""
        import re
        
        # 匹配 var htmlData = {...}
        patterns = [
            r'var\s+detailData\s*=\s*(\{.*?\});',
            r'"itemInfoModel"\s*:\s*(\{.*?\})',
            r'"apiItemInfo"\s*:\s*(\{.*?\})',
        ]
        
        for pattern in patterns:
            match = re.search(pattern, html, re.DOTALL)
            if match:
                try:
                    # 清理JSON字符串
                    json_str = match.group(1)
                    json_str = self._clean_json_string(json_str)
                    return json.loads(json_str)
                except:
                    continue
        
        return {}
    
    def _clean_json_string(self, json_str: str) -> str:
        """清理JSON字符串"""
        # 移除注释
        json_str = re.sub(r'//.*?$', '', json_str, flags=re.MULTILINE)
        json_str = re.sub(r'/\*.*?\*/', '', json_str, flags=re.DOTALL)
        return json_str
    
    def _parse_taobao_dom(self, soup: BeautifulSoup, product_id: str) -> ProductInfo:
        """从DOM解析淘宝商品信息"""
        product = ProductInfo()
        product.platform = '淘宝'
        product.product_id = product_id
        
        try:
            # 标题
            title_elem = soup.select_one('#J_Title h3, .tb-title h3, h3[data-title]')
            if title_elem:
                product.title = title_elem.get_text(strip=True)
            
            # 价格
            price_elem = soup.select_one('#J_StrPriceModBox .tm-price, .tb-price')
            if price_elem:
                product.price = format_price(price_elem.get_text())
            
            # 店铺名
            shop_elem = soup.select_one('.shop-name, #J_ShopInfo .shop-name')
            if shop_elem:
                product.shop_name = shop_elem.get_text(strip=True)
            
            # 主图
            main_images = soup.select('#J_UlThumb li img, .tb-thumb img')
            product.main_images = [img.get('src', '') or img.get('data-src', '') for img in main_images]
            
        except Exception as e:
            print(f"DOM解析淘宝失败: {e}")
        
        return product
    
    def _parse_tmall(self, url: str, cookies: str = None) -> Optional[ProductInfo]:
        """解析天猫商品"""
        # 天猫和淘宝类似，大部分逻辑通用
        return self._parse_taobao(url, cookies)
    
    def _parse_jd(self, url: str, cookies: str = None) -> Optional[ProductInfo]:
        """解析京东商品"""
        product_id = self.parse_product_id(url, 'jd')
        
        headers = dict(self.session.headers)
        if cookies:
            headers['Cookie'] = cookies
        
        try:
            response = self.session.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            
            product = ProductInfo()
            product.platform = '京东'
            product.product_id = product_id
            product.source_url = url
            
            # 从页面提取京东数据
            import re
            
            # 提取SKU配置
            sku_match = re.search(r'colorSize\[\]\s*=\s*(\[.*?\]);', response.text, re.DOTALL)
            if sku_match:
                try:
                    product.sku_info = json.loads(sku_match.group(1))
                except:
                    pass
            
            # 提取图片
            image_pattern = r'"imageList"\s*:\s*\[(.*?)\]'
            image_match = re.search(image_pattern, response.text, re.DOTALL)
            if image_match:
                images = re.findall(r'"(https?://[^"]+\.jpg)"', image_match.group(1))
                product.main_images = images
            
            # 提取标题
            title_match = re.search(r'<title>(.*?)</title>', response.text)
            if title_match:
                product.title = title_match.group(1).replace('-京东JD.COM', '').strip()
            
            # 提取价格
            price_match = re.search(r'"J_"(\d+)"\s*:\s*"([\d.]+)"', response.text)
            if price_match:
                product.price = float(price_match.group(2))
            
            # 店铺信息
            shop_match = re.search(r'"shopName"\s*:\s*"([^"]+)"', response.text)
            if shop_match:
                product.shop_name = shop_match.group(1)
            
            return product
            
        except Exception as e:
            print(f"京东解析失败: {e}")
            return None
    
    def _parse_pdd(self, url: str, cookies: str = None) -> Optional[ProductInfo]:
        """解析拼多多商品"""
        product_id = self.parse_product_id(url, 'pdd')
        
        headers = dict(self.session.headers)
        if cookies:
            headers['Cookie'] = cookies
        
        try:
            response = self.session.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            
            product = ProductInfo()
            product.platform = '拼多多'
            product.product_id = product_id
            product.source_url = url
            
            # 拼多多使用CSR渲染，需要特殊处理
            import re
            
            # 提取JSON数据
            data_match = re.search(r'window\.__INIT_PROPS__\s*=\s*(\{.*?\});', response.text, re.DOTALL)
            if data_match:
                try:
                    data = json.loads(data_match.group(1))
                    # 解析数据结构
                    if 'goods' in data:
                        goods = data['goods']
                        product.title = goods.get('goods_name', '')
                        product.price = float(goods.get('min_group_price', 0)) / 100
                        product.main_images = [goods.get('goods_image_url', '')]
                        product.shop_name = goods.get('mall_name', '')
                except:
                    pass
            
            return product
            
        except Exception as e:
            print(f"拼多多解析失败: {e}")
            return None
    
    def _parse_1688(self, url: str, cookies: str = None) -> Optional[ProductInfo]:
        """解析1688商品"""
        product_id = self.parse_product_id(url, '1688')
        
        headers = dict(self.session.headers)
        if cookies:
            headers['Cookie'] = cookies
        
        try:
            response = self.session.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            
            product = ProductInfo()
            product.platform = '1688'
            product.product_id = product_id
            product.source_url = url
            
            import re
            
            # 提取标题
            title_match = re.search(r'<title>(.*?)</title>', response.text)
            if title_match:
                product.title = title_match.group(1).replace('-阿里巴巴', '').strip()
            
            # 提取价格
            price_match = re.search(r'"priceRange"\s*:\s*\[([\d.,]+)', response.text)
            if price_match:
                product.price = float(price_match.group(1).split(',')[0])
            
            # 提取图片
            image_pattern = r'"imagePath"\s*:\s*"([^"]+)"'
            images = re.findall(image_pattern, response.text)
            product.main_images = [f"https:{img}" if img.startswith('//') else img for img in images[:10]]
            
            return product
            
        except Exception as e:
            print(f"1688解析失败: {e}")
            return None
    
    def _parse_generic(self, url: str, platform: str, cookies: str = None) -> ProductInfo:
        """通用解析方法"""
        product = ProductInfo()
        product.platform = self.PLATFORM_CONFIGS[platform]['name']
        product.product_id = self.parse_product_id(url, platform)
        product.source_url = url
        
        headers = dict(self.session.headers)
        if cookies:
            headers['Cookie'] = cookies
        
        try:
            response = self.session.get(url, headers=headers, timeout=30)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'lxml')
            
            # 尝试提取标题
            if soup.title:
                product.title = soup.title.string or ""
            
            # 尝试提取图片
            images = soup.select('img')
            product.main_images = [
                img.get('src', '') or img.get('data-src', '') 
                for img in images[:20] 
                if img.get('src') or img.get('data-src')
            ]
            
        except Exception as e:
            print(f"通用解析失败: {e}")
        
        return product
    
    def _build_product_info(self, platform: str, product_id: str, data: dict) -> ProductInfo:
        """根据JSON数据构建商品信息"""
        product = ProductInfo()
        product.platform = self.PLATFORM_CONFIGS[platform]['name']
        product.product_id = product_id
        
        # 根据平台数据结构提取字段
        if platform == 'taobao':
            # 淘宝数据结构
            item = data.get('item', {})
            product.title = item.get('title', '')
            product.main_images = item.get('images', [])
            product.price = float(item.get('price', 0))
            
        return product
    
    def batch_collect(self, urls: List[str], cookies: str = None, max_workers: int = 3) -> List[ProductInfo]:
        """批量采集多个商品"""
        results = []
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_url = {
                executor.submit(self.collect, url, cookies): url 
                for url in urls
            }
            
            for future in as_completed(future_to_url):
                url = future_to_url[future]
                try:
                    product = future.result()
                    if product:
                        results.append(product)
                        print(f"✓ 采集成功: {product.title[:30]}...")
                except Exception as e:
                    print(f"✗ 采集失败: {url}, 错误: {e}")
        
        return results
    
    def download_product_images(self, product: ProductInfo, save_dir: str) -> Dict[str, List[str]]:
        """下载商品的所有图片"""
        ensure_dir(save_dir)
        
        downloaded = {
            'main': [],
            'detail': [],
            'video': ''
        }
        
        # 下载主图
        for i, url in enumerate(product.main_images):
            if url:
                ext = get_file_extension(url)
                save_path = os.path.join(save_dir, f"main_{i}{ext}")
                if download_image(url, save_path):
                    downloaded['main'].append(save_path)
        
        # 下载详情图
        for i, url in enumerate(product.detail_images):
            if url:
                ext = get_file_extension(url)
                save_path = os.path.join(save_dir, f"detail_{i}{ext}")
                if download_image(url, save_path):
                    downloaded['detail'].append(save_path)
        
        return downloaded
