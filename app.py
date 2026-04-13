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
from 发布 import XiaohongshuPublisher, get_publisher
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


@app.route('/image_gen')
def image_gen_page():
    """图片生成页面"""
    return render_template('image_gen.html')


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


@app.route('/api/image/generate', methods=['POST'])
def api_image_generate():
    """图片识别 + AI生成文案"""
    if not text_rewriter or not text_rewriter.available:
        return jsonify({'success': False, 'error': 'AI服务未配置，请先在 config/config.yaml 中配置 API Key'})
    
    if 'image' not in request.files:
        return jsonify({'success': False, 'error': '请上传图片'})
    
    platform = request.form.get('platform', 'xiaohongshu')
    
    # 保存临时图片
    import time
    import base64
    img_file = request.files['image']
    img_bytes = img_file.read()
    
    # 转为 base64 给 AI
    img_b64 = base64.b64encode(img_bytes).decode('utf-8')
    
    # 检测图片类型
    if img_bytes.startswith(b'\xff\xd8'):
        mime = 'image/jpeg'
    elif img_bytes.startswith(b'\x89PNG'):
        mime = 'image/png'
    else:
        mime = 'image/webp'
    
    img_data_url = f"data:{mime};base64,{img_b64}"
    
    try:
        result = text_rewriter.generate_from_image(img_data_url, platform)
        return jsonify({
            'success': True,
            'result': {
                'title': result.title,
                'content': result.content,
                'hashtags': result.hashtags,
                'product_info': result.product_info
            }
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': str(e)})


# ==================== RPA 发布接口 ====================

@app.route('/api/rpa/save_image', methods=['POST'])
def api_rpa_save_image():
    """保存上传图片到临时目录，供 RPA 发布使用"""
    if 'image' not in request.files:
        return jsonify({'success': False, 'error': '请上传图片'})
    
    img_file = request.files['image']
    img_bytes = img_file.read()
    
    # 保存到临时目录
    import time
    tmp_dir = os.path.join(os.path.dirname(__file__), 'data', 'tmp')
    os.makedirs(tmp_dir, exist_ok=True)
    
    # 根据文件头判断扩展名
    if img_bytes.startswith(b'\xff\xd8'):
        ext = '.jpg'
    elif img_bytes.startswith(b'\x89PNG'):
        ext = '.png'
    else:
        ext = '.webp'
    
    filename = f"publish_{int(time.time())}{ext}"
    filepath = os.path.join(tmp_dir, filename)
    
    with open(filepath, 'wb') as f:
        f.write(img_bytes)
    
    return jsonify({'success': True, 'path': filepath})


@app.route('/api/rpa/publish', methods=['POST'])
def api_rpa_publish():
    """
    RPA 浏览器自动化发布
    直接操作浏览器发布，无需平台API权限
    """
    data = request.json or {}
    platform = data.get('platform', 'xiaohongshu')
    content = data.get('content', '') or ''
    title = data.get('title', '') or ''
    images = data.get('images', [])
    headless = data.get('headless', False)

    raw_tags = data.get('hashtags')
    if raw_tags is None:
        raw_tags = []
    elif isinstance(raw_tags, str):
        raw_tags = [raw_tags]
    norm_tags = []
    for h in raw_tags:
        s = str(h).strip()
        if not s:
            continue
        norm_tags.append(s if s.startswith('#') else f'#{s}')
    tag_line = ' '.join(norm_tags)
    content_body = content.strip()
    if tag_line:
        content_body = (
            f'{content_body}\n\n{tag_line}'.strip() if content_body else tag_line
        )

    if not images:
        return jsonify({'success': False, 'error': '请提供图片'})

    merged_preview = f"{title}\n\n{content_body}".strip()
    print(f"\n🤖 启动 RPA 发布 -> {platform}")
    print(f"   内容长度: {len(merged_preview)} 字")
    print(f"   图片数量: {len(images)} 张")
    
    publisher = None
    try:
        publisher = get_publisher(platform, headless=headless)
        publisher.start()
        
        # 加载已保存的登录状态
        if publisher.load_session(publisher.session_file):
            print(f"   ✅ 已加载登录状态")
        else:
            print(f"   ⏳ 首次登录，请扫码...")
            if not publisher.wait_for_login(timeout=180):
                return jsonify({'success': False, 'error': '登录超时，请重试'})
            if publisher.persist_session():
                print(f"   ✅ 登录状态已保存")
        
        # 执行发布（正文含话题；标题由 RPA 与正文首段合并展示）
        result = publisher.publish(
            title=title,
            content=content_body,
            images=images
        )
        
        if result.success:
            try:
                data_manager.add_publish_record(
                    platform=platform,
                    title=title or (merged_preview[:80] if merged_preview else ''),
                    status='success',
                    content_url=result.url,
                    content_id=result.post_id,
                    media_urls=[os.path.abspath(p) for p in images if p],
                    content_data={'source': 'rpa', 'preview': merged_preview[:2000]},
                )
            except Exception:
                pass
            try:
                if publisher.persist_session():
                    print(f"   ✅ 会话已更新到磁盘（下次发布可复用 Cookie）")
            except Exception:
                pass
            msg = (
                f'发布成功！帖子ID: {result.post_id}'
                if result.post_id
                else '发布成功'
            )
            return jsonify({
                'success': True,
                'platform': result.platform,
                'url': result.url,
                'post_id': result.post_id,
                'message': msg
            })
        else:
            return jsonify({
                'success': False,
                'error': result.error or '发布失败，请检查页面状态'
            })
            
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'success': False, 'error': f'发布异常: {str(e)}'})
    finally:
        if publisher:
            try:
                publisher.stop()
            except Exception:
                pass


@app.route('/api/rpa/login', methods=['POST'])
def api_rpa_login():
    """
    RPA 登录 - 让用户扫码登录平台
    登录成功后保存状态，下次无需再登录
    """
    data = request.json
    platform = data.get('platform', 'xiaohongshu')
    
    print(f"\n📱 启动 RPA 登录 -> {platform}")
    
    publisher = None
    try:
        publisher = get_publisher(platform, headless=False)
        publisher.start()
        
        # 打开登录页面
        publisher.page.goto(f'https://creator.{platform}.com/', timeout=15000)
        publisher.wait_for_timeout(3000)
        
        print(f"   当前URL: {publisher.page.url}")
        
        # 等待扫码登录
        if publisher.wait_for_login(timeout=180):
            if publisher.persist_session():
                print(f"   ✅ 登录成功，状态已保存！")
            return jsonify({
                'success': True,
                'message': f'{platform} 登录成功，状态已保存！'
            })
        else:
            return jsonify({'success': False, 'error': '登录超时'})
            
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})
    finally:
        if publisher:
            try:
                publisher.stop()
            except Exception:
                pass


@app.route('/api/rpa/status', methods=['GET'])
def api_rpa_status():
    """检查 RPA 登录状态"""
    platform = request.args.get('platform', 'xiaohongshu')
    session_file = os.path.join(
        os.path.dirname(__file__), '发布', 'sessions',
        f'{platform}.json'
    )
    
    logged_in = os.path.exists(session_file)
    return jsonify({
        'success': True,
        'platform': platform,
        'logged_in': logged_in,
        'session_file': session_file if logged_in else None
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
    port = config.get('app', {}).get('port', 5001)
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
