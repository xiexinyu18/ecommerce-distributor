"""
分发模块 - 平台账号授权与内容发布
"""
import os
import json
import time
import sqlite3
import hashlib
import requests
from typing import List, Dict, Optional
from dataclasses import dataclass, asdict
from pathlib import Path
from datetime import datetime
import yaml


@dataclass
class PlatformAccount:
    """平台账号信息"""
    platform: str
    platform_name: str
    access_token: str
    refresh_token: str
    expires_at: float
    user_id: str
    nickname: str
    avatar: str = ""
    status: str = "active"  # active/expired/disabled
    auth_time: str = ""


@dataclass
class PublishResult:
    """发布结果"""
    platform: str
    success: bool
    content_id: str = ""
    content_url: str = ""
    error: str = ""
    publish_time: str = ""
    title: str = ""
    platform_response: Dict = None


class Distributor:
    """内容分发器"""
    
    # 平台OAuth配置
    OAUTH_URLS = {
        'douyin': {
            'authorize': 'https://open.douyin.com/oauth/authorize',
            'token': 'https://open.douyin.com/oauth/access_token',
            'refresh': 'https://open.douyin.com/oauth/refresh_token',
            'publish': 'https://open.douyin.com/video/data/upload'
        },
        'xiaohongshu': {
            'authorize': 'https:// creators.xiaohongshu.com/creator/oauth/authorize',
            'token': 'https:// creators.xiaohongshu.com/creator/oauth/access_token',
            'publish': 'https:// creators.xiaohongshu.com/creator/post'
        },
        'kuaishou': {
            'authorize': 'https://open.kuaishou.com/oauth2/authorize',
            'token': 'https://open.kuaishou.com/oauth2/access_token',
            'publish': 'https://open.kuaishou.com/api/open_platform/v1/video/upload'
        },
        'weishi': {
            'authorize': 'https://channels.weixin.qq.com/login/auth',
            'token': 'https://api.weixin.qq.com/cgi-bin/token',
            'publish': 'https://api.weixin.qq.com/cgi-bin/material/add_material'
        }
    }
    
    def __init__(self, config_path: str = None, db_path: str = None):
        # 加载配置
        if config_path is None:
            config_path = Path(__file__).parent.parent / "config" / "config.yaml"
        
        with open(config_path, 'r', encoding='utf-8') as f:
            self.config = yaml.safe_load(f)
        
        self.publish_settings = self.config.get('publish_settings', {})
        
        # 数据库路径
        if db_path is None:
            db_path = Path(__file__).parent.parent / self.config.get('storage', {}).get('db_path', './data/distributor.db')
        
        self.db_path = db_path
        self._init_db()
        
        # 加载已授权账号
        self.accounts = self._load_accounts()
    
    def _init_db(self):
        """初始化数据库"""
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # 发布记录表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS publish_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                title TEXT,
                content_id TEXT,
                content_url TEXT,
                status TEXT DEFAULT 'pending',  -- pending/success/failed/reviewing
                error TEXT,
                publish_time TEXT,
                scheduled_time TEXT,
                create_time TEXT DEFAULT CURRENT_TIMESTAMP,
                update_time TEXT DEFAULT CURRENT_TIMESTAMP,
                product_id TEXT,
                original_url TEXT,
                media_urls TEXT,  -- JSON格式存储媒体文件路径
                content_data TEXT  -- JSON格式存储完整内容数据
            )
        ''')
        
        # 账号表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS platform_accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                platform_name TEXT,
                user_id TEXT,
                nickname TEXT,
                avatar TEXT,
                access_token TEXT,
                refresh_token TEXT,
                expires_at REAL,
                status TEXT DEFAULT 'active',
                auth_time TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(platform, user_id)
            )
        ''')
        
        # 定时任务表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS scheduled_tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content_data TEXT NOT NULL,  -- JSON
                platforms TEXT NOT NULL,     -- JSON数组
                scheduled_time TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                create_time TEXT DEFAULT CURRENT_TIMESTAMP,
                execute_time TEXT,
                execute_result TEXT
            )
        ''')
        
        conn.commit()
        conn.close()
    
    def _load_accounts(self) -> Dict[str, PlatformAccount]:
        """加载已授权账号"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT * FROM platform_accounts WHERE status = "active"')
        rows = cursor.fetchall()
        conn.close()
        
        accounts = {}
        for row in rows:
            account = PlatformAccount(
                platform=row[1],
                platform_name=row[2] or '',
                user_id=row[3],
                nickname=row[4] or '',
                avatar=row[5] or '',
                access_token=row[6],
                refresh_token=row[7] or '',
                expires_at=row[8],
                status=row[9],
                auth_time=row[10]
            )
            accounts[account.platform] = account
        
        return accounts
    
    def get_oauth_url(self, platform: str, redirect_uri: str = None) -> str:
        """获取OAuth授权URL"""
        if platform not in self.OAUTH_URLS:
            raise ValueError(f"不支持的平台: {platform}")
        
        oauth_config = self.config.get('platforms', {}).get(platform, {})
        client_id = oauth_config.get('api_key', '')
        
        if not client_id:
            raise ValueError(f"平台 {platform} 未配置 API Key")
        
        if redirect_uri is None:
            redirect_uri = f"http://localhost:5000/oauth/callback/{platform}"
        
        urls = self.OAUTH_URLS[platform]
        
        # 构建授权URL
        if platform == 'douyin':
            scope = 'video.create video.data'
            params = f"?client_key={client_id}&redirect_uri={redirect_uri}&response_type=code&scope={scope}"
        elif platform == 'xiaohongshu':
            params = f"?client_id={client_id}&redirect_uri={redirect_uri}&response_type=code"
        elif platform == 'kuaishou':
            params = f"?app_id={client_id}&redirect_uri={redirect_uri}&response_type=code"
        else:
            params = f"?appid={client_id}&redirect_uri={redirect_uri}&response_type=code"
        
        return urls['authorize'] + params
    
    def handle_oauth_callback(self, platform: str, code: str) -> bool:
        """处理OAuth回调，获取access_token"""
        if platform not in self.OAUTH_URLS:
            raise ValueError(f"不支持的平台: {platform}")
        
        oauth_config = self.config.get('platforms', {}).get(platform, {})
        client_id = oauth_config.get('api_key', '')
        client_secret = oauth_config.get('api_secret', '')
        
        if not client_id or not client_secret:
            raise ValueError(f"平台 {platform} 缺少配置")
        
        urls = self.OAUTH_URLS[platform]
        
        # 获取token
        data = {
            'client_key': client_id,
            'client_secret': client_secret,
            'code': code,
            'grant_type': 'authorization_code'
        }
        
        if platform == 'xiaohongshu':
            data['client_id'] = data.pop('client_key')
        
        try:
            response = requests.post(urls['token'], data=data, timeout=30)
            result = response.json()
            
            if result.get('err_no') == 0 or result.get('access_token'):
                # 保存账号信息
                access_token = result.get('access_token', '')
                refresh_token = result.get('refresh_token', '')
                expires_in = result.get('expires_in', 0)
                expires_at = time.time() + expires_in
                
                # 获取用户信息
                user_info = self._get_user_info(platform, access_token)
                
                account = PlatformAccount(
                    platform=platform,
                    platform_name=self.config.get('platforms', {}).get(platform, {}).get('name', platform),
                    access_token=access_token,
                    refresh_token=refresh_token,
                    expires_at=expires_at,
                    user_id=user_info.get('user_id', ''),
                    nickname=user_info.get('nickname', ''),
                    avatar=user_info.get('avatar', ''),
                    auth_time=datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                )
                
                self._save_account(account)
                self.accounts[platform] = account
                
                return True
            else:
                print(f"获取token失败: {result}")
                return False
                
        except Exception as e:
            print(f"OAuth回调处理失败: {e}")
            return False
    
    def _get_user_info(self, platform: str, access_token: str) -> Dict:
        """获取用户信息"""
        # 不同平台的API不同，这里返回通用结构
        return {'user_id': '', 'nickname': '', 'avatar': ''}
    
    def _save_account(self, account: PlatformAccount):
        """保存账号到数据库"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT OR REPLACE INTO platform_accounts 
            (platform, platform_name, user_id, nickname, avatar, 
             access_token, refresh_token, expires_at, status, auth_time)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            account.platform, account.platform_name, account.user_id,
            account.nickname, account.avatar, account.access_token,
            account.refresh_token, account.expires_at, account.status,
            account.auth_time
        ))
        
        conn.commit()
        conn.close()
    
    def is_account_valid(self, platform: str) -> bool:
        """检查账号是否有效"""
        if platform not in self.accounts:
            return False
        
        account = self.accounts[platform]
        
        # 检查是否过期
        if time.time() > account.expires_at:
            # 尝试刷新token
            return self._refresh_token(platform)
        
        return account.status == 'active'
    
    def _refresh_token(self, platform: str) -> bool:
        """刷新access_token"""
        account = self.accounts[platform]
        
        if not account.refresh_token:
            return False
        
        oauth_config = self.config.get('platforms', {}).get(platform, {})
        client_id = oauth_config.get('api_key', '')
        client_secret = oauth_config.get('api_secret', '')
        
        urls = self.OAUTH_URLS[platform]
        
        data = {
            'client_key': client_id,
            'client_secret': client_secret,
            'refresh_token': account.refresh_token,
            'grant_type': 'refresh_token'
        }
        
        try:
            response = requests.post(urls['refresh'], data=data, timeout=30)
            result = response.json()
            
            if result.get('access_token'):
                account.access_token = result['access_token']
                account.expires_at = time.time() + result.get('expires_in', 0)
                
                if result.get('refresh_token'):
                    account.refresh_token = result['refresh_token']
                
                self._save_account(account)
                return True
                
        except Exception as e:
            print(f"刷新token失败: {e}")
        
        return False
    
    def publish(self, platform: str, content: Dict) -> PublishResult:
        """
        发布内容到指定平台
        
        Args:
            platform: 平台标识
            content: 内容数据 {
                'type': 'video'/'image_text',
                'title': '标题',
                'content': '正文',
                'images': ['图片路径列表'],
                'video': '视频路径',
                'hashtags': ['话题标签'],
                'cover': '封面图路径'
            }
        """
        result = PublishResult(
            platform=platform,
            success=False,
            title=content.get('title', ''),
            publish_time=datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        )
        
        if not self.is_account_valid(platform):
            result.error = f"平台 {platform} 未授权或授权已过期"
            return result
        
        account = self.accounts[platform]
        
        try:
            if platform == 'douyin':
                result = self._publish_douyin(account, content)
            elif platform == 'xiaohongshu':
                result = self._publish_xiaohongshu(account, content)
            elif platform == 'kuaishou':
                result = self._publish_kuaishou(account, content)
            else:
                result.error = f"平台 {platform} 暂不支持"
        except Exception as e:
            result.error = str(e)
        
        # 记录发布结果
        self._save_publish_result(result, content)
        
        return result
    
    def _publish_douyin(self, account: PlatformAccount, content: Dict) -> PublishResult:
        """发布到抖音"""
        result = PublishResult(platform='douyin', success=False)
        
        # 构建请求
        # 注意：实际API需要使用抖音开放平台SDK或按照其文档实现
        url = self.OAUTH_URLS['douyin']['publish']
        headers = {'Access-Token': account.access_token}
        
        if content.get('type') == 'video' and content.get('video'):
            # 视频发布
            files = {'video': open(content['video'], 'rb')}
            data = {
                'title': content.get('title', ''),
                'description': content.get('content', ''),
                'cover': open(content.get('cover', ''), 'rb') if content.get('cover') else None
            }
            
            response = requests.post(url, headers=headers, files=files, data=data, timeout=120)
            resp_data = response.json()
            
            if resp_data.get('err_no') == 0:
                result.success = True
                result.content_id = resp_data.get('video_id', '')
                result.content_url = f"https://www.douyin.com/video/{result.content_id}"
            else:
                result.error = resp_data.get('err_tips', '')
        
        return result
    
    def _publish_xiaohongshu(self, account: PlatformAccount, content: Dict) -> PublishResult:
        """发布到小红书"""
        result = PublishResult(platform='xiaohongshu', success=False)
        
        # 小红书开放平台API
        # 注意：需要申请创作者权限
        url = self.OAUTH_URLS['xiaohongshu']['publish']
        headers = {'Authorization': f'Bearer {account.access_token}'}
        
        # 构建笔记内容
        note_data = {
            'title': content.get('title', ''),
            'content': content.get('content', ''),
            'images': [open(img, 'rb') for img in content.get('images', [])],
            'topic_ids': content.get('hashtags', [])
        }
        
        # 这里需要按照小红书API文档调整
        response = requests.post(url, headers=headers, files=note_data, timeout=120)
        
        if response.ok:
            resp_data = response.json()
            if resp_data.get('success'):
                result.success = True
                result.content_id = resp_data.get('note_id', '')
        
        return result
    
    def _publish_kuaishou(self, account: PlatformAccount, content: Dict) -> PublishResult:
        """发布到快手"""
        result = PublishResult(platform='kuaishou', success=False)
        
        url = self.OAUTH_URLS['kuaishou']['publish']
        headers = {'AccessToken': account.access_token}
        
        if content.get('video'):
            files = {'file': open(content['video'], 'rb')}
            data = {
                'caption': content.get('content', ''),
                'title': content.get('title', '')
            }
            
            response = requests.post(url, headers=headers, files=files, data=data, timeout=120)
            
            if response.ok:
                result.success = True
                result.content_id = response.json().get('video_id', '')
        
        return result
    
    def _save_publish_result(self, result: PublishResult, content: Dict):
        """保存发布结果"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO publish_history 
            (platform, title, content_id, content_url, status, error, publish_time, media_urls, content_data)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            result.platform,
            result.title,
            result.content_id,
            result.content_url,
            'success' if result.success else 'failed',
            result.error,
            result.publish_time,
            json.dumps(content.get('images', [])),
            json.dumps(content, ensure_ascii=False)
        ))
        
        conn.commit()
        conn.close()
    
    def batch_publish(self, platforms: List[str], content: Dict) -> List[PublishResult]:
        """批量发布到多个平台"""
        results = []
        for platform in platforms:
            result = self.publish(platform, content)
            results.append(result)
        return results
    
    def schedule_publish(self, platforms: List[str], content: Dict, 
                        scheduled_time: datetime) -> str:
        """定时发布"""
        task_id = hashlib.md5(f"{time.time()}_{platforms}".encode()).hexdigest()[:12]
        
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO scheduled_tasks 
            (content_data, platforms, scheduled_time, status)
            VALUES (?, ?, ?, 'pending')
        ''', (
            json.dumps(content, ensure_ascii=False),
            json.dumps(platforms),
            scheduled_time.strftime('%Y-%m-%d %H:%M:%S')
        ))
        
        conn.commit()
        conn.close()
        
        return task_id
    
    def get_publish_history(self, platform: str = None, 
                            status: str = None, 
                            limit: int = 50) -> List[Dict]:
        """获取发布历史"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        query = 'SELECT * FROM publish_history WHERE 1=1'
        params = []
        
        if platform:
            query += ' AND platform = ?'
            params.append(platform)
        
        if status:
            query += ' AND status = ?'
            params.append(status)
        
        query += ' ORDER BY create_time DESC LIMIT ?'
        params.append(limit)
        
        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()
        
        columns = ['id', 'platform', 'title', 'content_id', 'content_url', 
                  'status', 'error', 'publish_time', 'scheduled_time',
                  'create_time', 'update_time', 'product_id', 'original_url', 
                  'media_urls', 'content_data']
        
        results = []
        for row in rows:
            record = dict(zip(columns, row))
            # 解析JSON字段
            if record.get('media_urls'):
                record['media_urls'] = json.loads(record['media_urls'])
            if record.get('content_data'):
                record['content_data'] = json.loads(record['content_data'])
            results.append(record)
        
        return results
    
    def get_accounts_status(self) -> Dict[str, Dict]:
        """获取各平台账号状态"""
        status = {}
        for platform, config in self.config.get('platforms', {}).items():
            is_configured = bool(config.get('api_key'))
            is_authorized = platform in self.accounts and self.is_account_valid(platform)
            
            status[platform] = {
                'name': config.get('name', platform),
                'enabled': config.get('enabled', False),
                'configured': is_configured,
                'authorized': is_authorized,
                'nickname': self.accounts[platform].nickname if is_authorized else None
            }
        
        return status
