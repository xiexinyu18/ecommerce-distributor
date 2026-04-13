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
from utils import download_image, get_file_extension, generate_id, format_price

# 尝试导入 Selenium（用于JS渲染页面）
try:
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.chrome.service import Service
    from webdriver_manager.chrome import ChromeDriverManager
    SELENIUM_AVAILABLE = True
    print("[INFO] Selenium 已加载，将使用浏览器采集")
except ImportError as e:
    SELENIUM_AVAILABLE = False
    print(f"[WARN] Selenium 导入失败: {e}，将使用普通HTTP请求")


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
                r'item\.taobao\.com/item\.htm',
                r'world\.taobao\.com/product/[\w-]+-(\d+)\.htm'
            ],
            'api': 'taobao'
        },
        'tmall': {
            'name': '天猫',
            'patterns': [
                r'detail\.tmall\.com/item\.htm',
                r'[\w-]+\.tmall\.com/item\.htm'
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
                r'(mobile\.yangkeduo\.com|you\.gduwk\.com)/goods\.html',
                r'pdd\.ddx\.cc/goods\.html'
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
    
    def __init__(self):
        pass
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
        # 优先从URL参数中提取 id=xxx 或 goods_id=xxx
        id_match = re.search(r'[?&]id=(\d+)', url)
        if id_match:
            return id_match.group(1)

        # 京东 / 1688 路径格式
        if platform == 'jd':
            match = re.search(r'item\.jd\.com/(\d+)\.html', url)
        elif platform == '1688':
            match = re.search(r'detail\.1688\.com/offer/(\d+)\.html', url)
        else:
            # 淘宝/天猫 - 直接匹配数字
            match = re.search(r'/(\d{10,})\.htm', url)
            if not match:
                # 兜底：找任意位置的10位以上数字
                match = re.search(r'/(\d{13,})', url)

        if match:
            return match.group(1)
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

        if not product_id:
            print(f"无法从URL提取商品ID: {url}")
            return None

        # 优先用Selenium（支持JS渲染）
        print(f"[DEBUG] SELENIUM_AVAILABLE = {SELENIUM_AVAILABLE}")
        if SELENIUM_AVAILABLE:
            try:
                print(f"[DEBUG] 开始Selenium采集: {url}")
                product = self._parse_taobao_selenium(url, cookies)
                if product and product.title:
                    return product
            except Exception as e:
                print(f"[ERROR] Selenium解析失败: {e}")

        # Selenium不可用或不成功，尝试其他方式
        headers = dict(self.session.headers)
        if cookies:
            headers['Cookie'] = cookies

        # 方法1: 移动版页面
        try:
            mobile_url = f"https://h5.m.taobao.com/awp/core/detail.htm?id={product_id}"
            mobile_response = self.session.get(mobile_url, headers=headers, timeout=30)
            print(f"[DEBUG] 移动版状态: {mobile_response.status_code}, 内容长度: {len(mobile_response.text)}")
            product = self._parse_taobao_mobile(mobile_response.text, product_id)
            if product:
                return product
        except Exception as e:
            print(f"移动版解析失败: {e}")

        # 方法2: PC页面提取JSON
        try:
            response = self.session.get(url, headers=headers, timeout=30)
            product_data = self._extract_taobao_data(response.text)
            if product_data:
                return self._build_product_info('taobao', product_id, product_data)
            return self._parse_taobao_dom(BeautifulSoup(response.text, 'lxml'), product_id)
        except Exception as e:
            print(f"PC页面解析失败: {e}")

        return None

    def _parse_taobao_api(self, product_id: str, headers: dict) -> Optional[ProductInfo]:
        """通过淘宝客API接口获取数据（需要登录Cookie）"""
        # 淘宝详情接口
        api_url = f"https://detailskip.taobao.com/service/getH5ItemInfo.htm?itemId={product_id}&_ksTS=1"
        resp = self.session.get(api_url, headers=headers, timeout=20)
        print(f"[DEBUG] API响应状态: {resp.status_code}")
        print(f"[DEBUG] API响应内容前200字: {resp.text[:200]}")
        data = resp.json()

        if data.get('status') == 200 and 'itemInfoModel' in data:
            item = data['itemInfoModel']
            product = ProductInfo()
            product.platform = '淘宝'
            product.product_id = product_id
            product.title = item.get('title', '')
            product.price = float(item.get('price', {}).get('price', 0))
            product.main_images = [f"https:{img}" for img in item.get('mainImages', []) if img]
            product.shop_name = item.get('seller', {}).get('nick', '')
            return product

        return None

    def _parse_taobao_mobile(self, html: str, product_id: str) -> Optional[ProductInfo]:
        """解析淘宝移动版页面"""
        import json as json_lib

        product = ProductInfo()
        product.platform = '淘宝'
        product.product_id = product_id

        # 尝试从页面中找到JSON数据
        patterns = [
            r'"title"\s*:\s*"([^"]+)"',
            r'"price"\s*:\s*"?([\d.]+)"?',
            r'"originalPrice"\s*:\s*"?([\d.]+)"?',
        ]

        soup = BeautifulSoup(html, 'lxml')

        # 提取标题
        title_match = re.search(r'"title"\s*:\s*"([^"]+)"', html)
        if title_match:
            product.title = title_match.group(1)

        # 提取价格
        price_match = re.search(r'"price"\s*:\s*"?([\d.]+)"?', html)
        if price_match:
            product.price = float(price_match.group(1))

        # 提取图片列表
        img_pattern = r'(https?://img\.taobao\.com[^\s"\'<>]+)'
        images = re.findall(img_pattern, html)
        product.main_images = list(set(images))[:20]

        # 提取店铺名
        shop_match = re.search(r'"shopName"\s*:\s*"([^"]+)"', html)
        if shop_match:
            product.shop_name = shop_match.group(1)

        # DOM兜底
        if not product.title:
            title_elem = soup.select_one('h2.title, .item-title, [class*="title"]')
            if title_elem:
                product.title = title_elem.get_text(strip=True)

        print(f"[DEBUG] Mobile解析结果 - 标题: {product.title}, 价格: {product.price}, 图片数: {len(product.main_images)}, 店铺: {product.shop_name}")
        return product if product.title else None

    def _parse_taobao_selenium(self, url: str, cookies: str = None) -> Optional[ProductInfo]:
        """用Selenium浏览器自动化抓取淘宝（支持JS渲染）"""
        if not SELENIUM_AVAILABLE:
            print("[ERROR] Selenium未安装，请运行: pip3 install selenium webdriver-manager")
            return None

        product_id = self.parse_product_id(url, 'taobao')
        if not product_id:
            return None

        product = ProductInfo()
        product.platform = '淘宝'
        product.product_id = product_id
        product.source_url = url

        try:
            # 启动Chrome无头浏览器（自动下载ChromeDriver）
            print("[DEBUG] 正在配置Chrome选项...")
            options = Options()
            options.add_argument('--headless')
            options.add_argument('--no-sandbox')
            options.add_argument('--disable-dev-shm-usage')
            options.add_argument('--disable-gpu')
            options.add_argument('--window-size=1920,1080')
            options.add_argument('user-agent=Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')

            # 使用 webdriver_manager 自动下载和管理 ChromeDriver
            print("[DEBUG] 正在初始化ChromeDriver（首次需要下载）...")
            service = Service(ChromeDriverManager().install())
            print("[DEBUG] ChromeDriver已就绪，启动浏览器...")
            driver = webdriver.Chrome(service=service, options=options)
            print("[DEBUG] 浏览器已启动，正在打开页面...")
            driver.get(url)
            print("[DEBUG] 页面已打开，等待加载...")

            # 设置Cookie（如果提供了）
            if cookies:
                try:
                    for cookie_str in cookies.split(';'):
                        cookie_str = cookie_str.strip()
                        if '=' in cookie_str:
                            name, value = cookie_str.split('=', 1)
                            driver.add_cookie({
                                'name': name.strip(),
                                'value': value.strip(),
                                'domain': '.taobao.com',
                                'path': '/'
                            })
                    driver.refresh()
                except Exception as e:
                    print(f"[DEBUG] 设置Cookie失败: {e}")

            # 等待页面加载完成
            print("[DEBUG] Selenium正在等待页面加载...")
            time.sleep(5)  # 等待JS执行

            # 尝试获取页面源码
            html = driver.page_source
            print(f"[DEBUG] Selenium获取页面长度: {len(html)}")

            # 从页面源码解析
            soup = BeautifulSoup(html, 'lxml')

            # 提取标题
            title_elem = soup.select_one('#J_Title h3, .tb-title h3, h3[data-title], [class*="title"]')
            if title_elem:
                product.title = title_elem.get_text(strip=True)

            # 提取价格
            price_elem = soup.select_one('#J_StrPriceModBox .tm-price, .tb-price, [class*="price"]')
            if price_elem:
                product.price = format_price(price_elem.get_text())

            # 提取图片
            images = soup.select('#J_UlThumb li img, .tb-thumb img, [class*="main-image"] img')
            product.main_images = []
            for img in images:
                src = img.get('src') or img.get('data-src', '')
                if src:
                    if src.startswith('//'):
                        src = 'https:' + src
                    product.main_images.append(src)

            # 提取店铺名
            shop_elem = soup.select_one('.shop-name, #J_ShopInfo .shop-name, [class*="shop"]')
            if shop_elem:
                product.shop_name = shop_elem.get_text(strip=True)

            # 提取描述
            desc_elem = soup.select_one('#J_DecorateRoot, [class*="desc"]')
            if desc_elem:
                product.description = desc_elem.get_text(strip=True)[:500]

            driver.quit()

            print(f"[DEBUG] Selenium解析 - 标题: {product.title[:30] if product.title else '无'}, 价格: {product.price}, 图片数: {len(product.main_images)}")
            return product if product.title else None

        except Exception as e:
            print(f"[ERROR] Selenium采集失败: {e}")
            try:
                driver.quit()
            except:
                pass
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
