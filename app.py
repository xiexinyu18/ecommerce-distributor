"""
电商内容分发工具 - Web主界面
"""
import os
import json
import yaml
from pathlib import Path
from datetime import datetime
from flask import Flask, render_template, request, jsonify, redirect, url_for, session
from flask_cors import CORS

# 导入各模块
from 采集 import ProductCollector
from 加工 import AITextRewriter, ImageProcessor
from 分发 import Distributor
from 数据管理 import DataManager
from utils import load_config, ensure_dir


# 创建Flask应用
app = Flask(__name__, 
            template_folder='templates',
            static_folder='static')
app.secret_key = 'ecommerce-distributor-secret-key-change-in-production'
CORS(app)

# 加载配置
config = load_config()

# 初始化各模块
collector = ProductCollector()
text_rewriter = None
image_processor = ImageProcessor()
distributor = Distributor()
data_manager = DataManager()

# 确保目录存在
ensure_dir(config.get('storage', {}).get('images_dir', './data/images'))
ensure_dir(config.get('storage', {}).get('output_dir', './output'))


# ==================== 页面路由 ====================

@app.route('/')
def index():
    """首页"""
    stats = data_manager.get_storage_stats()
    publish_stats = data_manager.get_publish_stats()
    products = data_manager.get_products(limit=10)
    accounts = distributor.get_accounts_status()
    
    return render_template('index.html',
                         stats=stats,
                         publish_stats=publish_stats,
                         recent_products=products,
                         accounts=accounts)


@app.route('/collect')
def collect_page():
    """采集页面"""
    return render_template('collect.html')


@app.route('/editor')
def editor_page():
    """编辑页面"""
    product_id = request.args.get('product_id', type=int)
    product = data_manager.get_product(product_id) if product_id else None
    platforms = distributor.get_accounts_status()
    
    return render_template('editor.html',
                         product=product,
                         platforms=platforms,
                         style_options=text_rewriter.get_style_options() if text_rewriter else {})


@app.route('/publish')
def publish_page():
    """发布管理页面"""
    history = data_manager.get_publish_history(limit=50)
    accounts = distributor.get_accounts_status()
    
    return render_template('publish.html',
                         history=history,
                         accounts=accounts)


@app.route('/history')
def history_page():
    """历史记录页面"""
    return render_template('history.html')


# ==================== API接口 ====================

@app.route('/api/collect', methods=['POST'])
def api_collect():
    """采集商品API"""
    data = request.json
    urls = data.get('urls', [])
    cookies = data.get('cookies', '')
    
    if not urls:
        return jsonify({'success': False, 'error': '请提供商品链接'})
    
    results = []
    for url in urls:
        try:
            product = collector.collect(url, cookies)
            if product:
                # 保存到数据库
                product_dict = {
                    'platform': product.platform,
                    'product_id': product.product_id,
                    'title': product.title,
                    'price': product.price,
                    'main_images': product.main_images,
                    'video_url': product.video_url,
                    'detail_images': product.detail_images,
                    'description': product.description,
                    'shop_name': product.shop_name,
                    'category': product.category,
                    'sales_count': product.sales_count,
                    'source_url': product.source_url,
                    'collect_time': product.collect_time
                }
                product_id = data_manager.save_product(product_dict)
                product_dict['id'] = product_id
                results.append({'success': True, 'product': product_dict})
            else:
                results.append({'success': False, 'url': url, 'error': '采集失败'})
        except Exception as e:
            results.append({'success': False, 'url': url, 'error': str(e)})
    
    return jsonify({
        'success': True,
        'results': results,
        'total': len(urls),
        'success_count': sum(1 for r in results if r.get('success'))
    })


@app.route('/api/products')
def api_products():
    """获取商品列表API"""
    page = request.args.get('page', 1, type=int)
    page_size = request.args.get('page_size', 20, type=int)
    platform = request.args.get('platform', None)
    
    offset = (page - 1) * page_size
    products = data_manager.get_products(limit=page_size, offset=offset, platform=platform)
    
    return jsonify({
        'success': True,
        'products': products,
        'page': page,
        'page_size': page_size
    })


@app.route('/api/products/<int:product_id>', methods=['GET', 'DELETE'])
def api_product(product_id):
    """单个商品API"""
    if request.method == 'DELETE':
        success = data_manager.delete_product(product_id)
        return jsonify({'success': success})
    else:
        product = data_manager.get_product(product_id)
        if product:
            return jsonify({'success': True, 'product': product})
        return jsonify({'success': False, 'error': '商品不存在'})


@app.route('/api/rewrite', methods=['POST'])
def api_rewrite():
    """AI改写API"""
    if not text_rewriter or not text_rewriter.available:
        return jsonify({'success': False, 'error': 'AI服务未配置'})
    
    data = request.json
    product_id = data.get('product_id')
    style = data.get('style', 'xiaohongshu')
    
    product = data_manager.get_product(product_id)
    if not product:
        return jsonify({'success': False, 'error': '商品不存在'})
    
    try:
        result = text_rewriter.rewrite(
            title=product.get('title', ''),
            description=product.get('description', ''),
            style=style
        )
        
        return jsonify({
            'success': True,
            'result': {
                'original_title': result.original_title,
                'rewritten_title': result.rewritten_title,
                'rewritten_desc': result.rewritten_desc,
                'style': result.style,
                'hashtags': result.hashtags,
                'word_count': result.word_count,
                'check_words': result.check_words
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/image/process', methods=['POST'])
def api_image_process():
    """图片处理API"""
    data = request.json
    image_path = data.get('image_path')
    operations = data.get('operations', ['resize'])
    platform = data.get('platform')
    
    if not image_path or not os.path.exists(image_path):
        return jsonify({'success': False, 'error': '图片不存在'})
    
    try:
        if platform:
            result_path = image_processor.crop_for_platform(image_path, platform)
        else:
            result_path = image_processor.process_image(image_path, operations)
        
        return jsonify({
            'success': True,
            'result_path': result_path
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/image/batch-crop', methods=['POST'])
def api_image_batch_crop():
    """批量裁剪API"""
    data = request.json
    image_paths = data.get('image_paths', [])
    platform = data.get('platform', 'xiaohongshu_3_4')
    
    if not image_paths:
        return jsonify({'success': False, 'error': '请提供图片列表'})
    
    try:
        results = image_processor.batch_crop(image_paths, platform)
        
        return jsonify({
            'success': True,
            'results': results
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/publish', methods=['POST'])
def api_publish():
    """发布内容API"""
    data = request.json
    platforms = data.get('platforms', [])
    content = data.get('content', {})
    
    if not platforms:
        return jsonify({'success': False, 'error': '请选择发布平台'})
    
    # 检查平台授权
    for p in platforms:
        if not distributor.is_account_valid(p):
            return jsonify({
                'success': False, 
                'error': f'平台 {p} 未授权或授权已过期，请先授权'
            })
    
    try:
        results = distributor.batch_publish(platforms, content)
        
        return jsonify({
            'success': True,
            'results': [
                {
                    'platform': r.platform,
                    'success': r.success,
                    'content_id': r.content_id,
                    'content_url': r.content_url,
                    'error': r.error
                } for r in results
            ]
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/schedule', methods=['POST'])
def api_schedule():
    """定时发布API"""
    data = request.json
    platforms = data.get('platforms', [])
    content = data.get('content', {})
    scheduled_time = data.get('scheduled_time')  # ISO格式时间
    
    if not platforms or not scheduled_time:
        return jsonify({'success': False, 'error': '参数不完整'})
    
    try:
        scheduled_dt = datetime.fromisoformat(scheduled_time)
        task_id = distributor.schedule_publish(platforms, content, scheduled_dt)
        
        return jsonify({
            'success': True,
            'task_id': task_id
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/oauth/<platform>')
def api_oauth(platform):
    """获取OAuth授权URL"""
    try:
        redirect_uri = request.args.get('redirect_uri', 
                                       f'http://localhost:{config.get("app", {}).get("port", 5000)}/oauth/callback/{platform}')
        auth_url = distributor.get_oauth_url(platform, redirect_uri)
        return jsonify({'success': True, 'auth_url': auth_url})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/oauth/callback/<platform>')
def oauth_callback(platform):
    """OAuth回调处理"""
    code = request.args.get('code')
    
    if not code:
        return jsonify({'success': False, 'error': '缺少授权码'})
    
    try:
        success = distributor.handle_oauth_callback(platform, code)
        if success:
            return redirect(url_for('publish_page'))
        return jsonify({'success': False, 'error': '授权失败'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/stats')
def api_stats():
    """统计API"""
    publish_stats = data_manager.get_publish_stats()
    storage_stats = data_manager.get_storage_stats()
    
    return jsonify({
        'success': True,
        'publish': publish_stats,
        'storage': storage_stats
    })


# ==================== 启动 ====================

if __name__ == '__main__':
    # 确保模板目录存在
    ensure_dir('templates')
    ensure_dir('static')
    
    # 尝试初始化AI
    try:
        text_rewriter = AITextRewriter()
        if not text_rewriter.available:
            print("⚠️ AI服务未配置，文案改写功能不可用")
            print("   请在 config/config.yaml 中配置 AI API Key")
    except Exception as e:
        print(f"⚠️ AI初始化失败: {e}")
    
    # 启动服务
    host = config.get('app', {}).get('host', '0.0.0.0')
    port = config.get('app', {}).get('port', 5000)
    debug = config.get('app', {}).get('debug', True)
    
    print(f"""
╔══════════════════════════════════════════════════════╗
║        电商内容分发工具 v1.0                           ║
║                                                      ║
║  🌐 访问地址: http://localhost:{port}                  ║
║                                                      ║
║  功能模块:                                            ║
║  - 📦 商品采集 (淘宝/天猫/京东/拼多多/1688)            ║
║  - ✏️  AI文案改写 (小红书/抖音/快手风格)              ║
║  - 🖼️  智能图片处理 (裁剪/去水印/滤镜)               ║
║  - 📢  多平台发布 (需配置平台API)                     ║
║                                                      ║
╚══════════════════════════════════════════════════════╝
    """)
    
    app.run(host=host, port=port, debug=debug)
