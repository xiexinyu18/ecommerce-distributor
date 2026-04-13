"""
RPA 发布器测试脚本
用法: python test_rpa.py [platform]
例如: python test_rpa.py xiaohongshu
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from 发布.rpa_publisher import get_publisher, XiaohongshuPublisher


def test_connection():
    """测试浏览器连接"""
    print("🔍 测试 Playwright + Chrome 连接...")
    publisher = XiaohongshuPublisher(headless=False)
    try:
        publisher.start()
        print("✅ 浏览器启动成功！")
        print(f"   当前 URL: {publisher.page.url}")
        publisher.stop()
        return True
    except Exception as e:
        print(f"❌ 浏览器启动失败: {e}")
        return False


def test_xiaohongshu_login():
    """测试小红书登录"""
    print("\n📱 测试小红书登录...")
    publisher = XiaohongshuPublisher(headless=False)
    try:
        publisher.start()
        
        # 打开创作者中心
        publisher.page.goto('https://creator.xiaohongshu.com/', timeout=15000)
        publisher.page.wait_for_timeout(3000)
        
        current_url = publisher.page.url
        print(f"   当前 URL: {current_url}")
        
        if 'creator.xiaohongshu.com' in current_url:
            print("✅ 已登录小红书！")
            publisher.stop()
            return True
        else:
            print("⏳ 未登录，请扫码...")
            if publisher.wait_for_login(timeout=180):
                # 保存登录状态
                os.makedirs(os.path.join(os.path.dirname(__file__), 'sessions'), exist_ok=True)
                publisher.save_session(publisher.session_file)
                print(f"✅ 登录成功，状态已保存到 {publisher.session_file}")
                publisher.stop()
                return True
            else:
                print("❌ 登录超时")
                publisher.stop()
                return False
                
    except Exception as e:
        print(f"❌ 测试失败: {e}")
        publisher.stop()
        return False


def test_publish_dry_run():
    """模拟发布流程（不上传真实图片）"""
    print("\n🧪 测试发布流程（干跑模式）...")
    publisher = XiaohongshuPublisher(headless=False)
    try:
        publisher.start()
        
        # 加载已保存的登录状态
        if publisher.load_session(publisher.session_file):
            print("✅ 已加载登录状态")
        else:
            print("⏳ 未找到登录状态，请先运行登录测试")
            publisher.stop()
            return False
        
        # 打开发布页面
        publisher.page.goto('https://creator.xiaohongshu.com/publish/publish', timeout=15000)
        publisher.page.wait_for_timeout(3000)
        
        print(f"   发布页面 URL: {publisher.page.url}")
        
        # 截图保存当前页面状态
        screenshot_path = os.path.join(os.path.dirname(__file__), 'debug_screenshot.png')
        publisher.page.screenshot(path=screenshot_path, full_page=True)
        print(f"📸 截图已保存: {screenshot_path}")
        
        # 打印页面 title 和主要元素
        print(f"   页面标题: {publisher.page.title()}")
        
        # 检查页面上有哪些 input[type=file]
        file_inputs = publisher.page.locator('input[type="file"]').all()
        print(f"   找到 {len(file_inputs)} 个文件上传 input")
        
        # 检查有没有发布按钮
        buttons = publisher.page.locator('button').all()
        print(f"   页面有 {len(buttons)} 个按钮")
        for btn in buttons[:5]:
            try:
                txt = btn.inner_text()
                if txt.strip():
                    print(f"     - 按钮: {txt.strip()[:50]}")
            except Exception:
                pass
        
        publisher.stop()
        return True
        
    except Exception as e:
        print(f"❌ 测试失败: {e}")
        publisher.stop()
        return False


if __name__ == '__main__':
    print("=" * 50)
    print("  RPA 发布器测试工具")
    print("=" * 50)
    
    mode = sys.argv[1] if len(sys.argv) > 1 else 'connection'
    
    if mode == 'connection':
        test_connection()
    elif mode == 'login':
        test_xiaohongshu_login()
    elif mode == 'publish':
        test_publish_dry_run()
    else:
        print(f"用法: python {sys.argv[0]} [connection|login|publish]")
        print("  connection - 测试浏览器连接")
        print("  login      - 测试小红书登录")
        print("  publish    - 测试发布流程（干跑）")
