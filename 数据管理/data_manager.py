"""
数据管理模块
负责：商品数据存储、发布历史、效果分析
"""
import os
import json
import sqlite3
import time
from typing import List, Dict, Optional
from pathlib import Path
from datetime import datetime, timedelta
from dataclasses import dataclass, asdict
import shutil


@dataclass
class ProductRecord:
    """商品记录"""
    id: int = None
    platform: str = ""
    product_id: str = ""
    title: str = ""
    price: float = 0.0
    main_images: str = ""  # JSON字符串
    video_url: str = ""
    detail_images: str = ""
    description: str = ""
    shop_name: str = ""
    category: str = ""
    sales_count: str = ""
    source_url: str = ""
    collect_time: str = ""
    status: str = "active"  # active/deleted/used
    create_time: str = ""


class DataManager:
    """数据管理器"""
    
    def __init__(self, db_path: str = None):
        if db_path is None:
            config_path = Path(__file__).parent.parent / "config" / "config.yaml"
            if config_path.exists():
                import yaml
                with open(config_path, 'r', encoding='utf-8') as f:
                    cfg = yaml.safe_load(f)
                db_path = Path(__file__).parent.parent / cfg.get('storage', {}).get('db_path', './data/distributor.db')
            else:
                db_path = Path(__file__).parent.parent / "data" / "distributor.db"
        
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_tables()
    
    def _init_tables(self):
        """初始化数据表"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        # 商品表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT,
                product_id TEXT,
                title TEXT,
                price REAL DEFAULT 0,
                main_images TEXT,
                video_url TEXT,
                detail_images TEXT,
                description TEXT,
                shop_name TEXT,
                category TEXT,
                sales_count TEXT,
                source_url TEXT,
                collect_time TEXT,
                status TEXT DEFAULT 'active',
                create_time TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # 发布记录表（如果不存在）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS publish_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                platform TEXT NOT NULL,
                title TEXT,
                content_id TEXT,
                content_url TEXT,
                status TEXT DEFAULT 'pending',
                error TEXT,
                publish_time TEXT,
                scheduled_time TEXT,
                create_time TEXT DEFAULT CURRENT_TIMESTAMP,
                update_time TEXT DEFAULT CURRENT_TIMESTAMP,
                product_id TEXT,
                original_url TEXT,
                media_urls TEXT,
                content_data TEXT
            )
        ''')
        
        # 任务表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_type TEXT,
                product_id INTEGER,
                status TEXT DEFAULT 'pending',
                config TEXT,
                result TEXT,
                create_time TEXT DEFAULT CURRENT_TIMESTAMP,
                update_time TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (product_id) REFERENCES products(id)
            )
        ''')
        
        conn.commit()
        conn.close()
    
    # ============ 商品管理 ============
    
    def save_product(self, product_data: Dict) -> int:
        """保存商品"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO products 
            (platform, product_id, title, price, main_images, video_url,
             detail_images, description, shop_name, category, 
             sales_count, source_url, collect_time, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')
        ''', (
            product_data.get('platform', ''),
            product_data.get('product_id', ''),
            product_data.get('title', ''),
            product_data.get('price', 0),
            json.dumps(product_data.get('main_images', []), ensure_ascii=False),
            product_data.get('video_url', ''),
            json.dumps(product_data.get('detail_images', []), ensure_ascii=False),
            product_data.get('description', ''),
            product_data.get('shop_name', ''),
            product_data.get('category', ''),
            product_data.get('sales_count', ''),
            product_data.get('source_url', ''),
            product_data.get('collect_time', '')
        ))
        
        product_id = cursor.lastrowid
        conn.commit()
        conn.close()
        
        return product_id
    
    def get_product(self, product_id: int) -> Optional[Dict]:
        """获取商品"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        cursor.execute('SELECT * FROM products WHERE id = ?', (product_id,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return self._row_to_product(row)
        return None
    
    def get_products(self, status: str = 'active', 
                    platform: str = None,
                    limit: int = 100,
                    offset: int = 0) -> List[Dict]:
        """获取商品列表"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        query = 'SELECT * FROM products WHERE status = ?'
        params = [status]
        
        if platform:
            query += ' AND platform = ?'
            params.append(platform)
        
        query += ' ORDER BY create_time DESC LIMIT ? OFFSET ?'
        params.extend([limit, offset])
        
        cursor.execute(query, params)
        rows = cursor.fetchall()
        conn.close()
        
        return [self._row_to_product(row) for row in rows]
    
    def delete_product(self, product_id: int, permanent: bool = False) -> bool:
        """删除商品"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        if permanent:
            cursor.execute('DELETE FROM products WHERE id = ?', (product_id,))
        else:
            cursor.execute(
                'UPDATE products SET status = "deleted" WHERE id = ?',
                (product_id,)
            )
        
        conn.commit()
        affected = cursor.rowcount
        conn.close()
        
        return affected > 0
    
    def _row_to_product(self, row) -> Dict:
        """行转商品字典"""
        return {
            'id': row[0],
            'platform': row[1],
            'product_id': row[2],
            'title': row[3],
            'price': row[4],
            'main_images': json.loads(row[5]) if row[5] else [],
            'video_url': row[6],
            'detail_images': json.loads(row[7]) if row[7] else [],
            'description': row[8],
            'shop_name': row[9],
            'category': row[10],
            'sales_count': row[11],
            'source_url': row[12],
            'collect_time': row[13],
            'status': row[14],
            'create_time': row[15]
        }
    
    # ============ 发布历史 ============
    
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
            if record.get('media_urls'):
                record['media_urls'] = json.loads(record['media_urls'])
            if record.get('content_data'):
                record['content_data'] = json.loads(record['content_data'])
            results.append(record)
        
        return results
    
    def add_publish_record(
        self,
        platform: str,
        title: str = '',
        status: str = 'success',
        content_url: str = None,
        content_id: str = None,
        error: str = None,
        product_id: str = None,
        original_url: str = None,
        media_urls: list = None,
        content_data: dict = None,
    ) -> int:
        """写入一条发布记录（含 RPA 等无开放平台回调的场景）"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        publish_time = now if status == 'success' else None
        cursor.execute(
            '''
            INSERT INTO publish_history (
                platform, title, content_id, content_url, status, error,
                publish_time, product_id, original_url, media_urls, content_data,
                create_time, update_time
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                platform,
                title[:500] if title else '',
                content_id,
                content_url,
                status,
                error,
                publish_time,
                str(product_id) if product_id is not None else None,
                original_url,
                json.dumps(media_urls, ensure_ascii=False) if media_urls else None,
                json.dumps(content_data, ensure_ascii=False) if content_data else None,
                now,
                now,
            ),
        )
        rid = cursor.lastrowid
        conn.commit()
        conn.close()
        return rid
    
    def get_publish_stats(self, days: int = 7) -> Dict:
        """获取发布统计"""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()
        
        since = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')
        
        # 总发布数
        cursor.execute(
            'SELECT COUNT(*) FROM publish_history WHERE create_time >= ?',
            (since,)
        )
        total = cursor.fetchone()[0]
        
        # 按平台统计
        cursor.execute('''
            SELECT platform, COUNT(*), SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END)
            FROM publish_history 
            WHERE create_time >= ?
            GROUP BY platform
        ''', (since,))
        
        platform_stats = {}
        for row in cursor.fetchall():
            platform_stats[row[0]] = {
                'total': row[1],
                'success': row[2] or 0,
                'failed': row[1] - (row[2] or 0)
            }
        
        # 按状态统计
        cursor.execute('''
            SELECT status, COUNT(*) 
            FROM publish_history 
            WHERE create_time >= ?
            GROUP BY status
        ''', (since,))
        
        status_stats = {row[0]: row[1] for row in cursor.fetchall()}
        
        conn.close()
        
        return {
            'period_days': days,
            'since': since,
            'total': total,
            'by_platform': platform_stats,
            'by_status': status_stats
        }
    
    # ============ 数据导出 ============
    
    def export_products(self, filepath: str, format: str = 'json'):
        """导出商品数据"""
        products = self.get_products(status='active', limit=10000)
        
        if format == 'json':
            with open(filepath, 'w', encoding='utf-8') as f:
                json.dump(products, f, ensure_ascii=False, indent=2)
        elif format == 'csv':
            import csv
            with open(filepath, 'w', encoding='utf-8-sig', newline='') as f:
                if products:
                    writer = csv.DictWriter(f, fieldnames=products[0].keys())
                    writer.writeheader()
                    writer.writerows(products)
        
        return len(products)
    
    def import_products(self, filepath: str) -> int:
        """导入商品数据"""
        with open(filepath, 'r', encoding='utf-8') as f:
            products = json.load(f)
        
        count = 0
        for p in products:
            self.save_product(p)
            count += 1
        
        return count
    
    # ============ 存储清理 ============
    
    def get_storage_stats(self) -> Dict:
        """获取存储统计"""
        data_dir = Path(self.db_path).parent
        
        total_size = 0
        file_count = 0
        
        if data_dir.exists():
            for f in data_dir.rglob('*'):
                if f.is_file():
                    total_size += f.stat().st_size
                    file_count += 1
        
        return {
            'data_dir': str(data_dir),
            'total_size_bytes': total_size,
            'total_size_mb': round(total_size / 1024 / 1024, 2),
            'file_count': file_count
        }
    
    def cleanup_old_files(self, days: int = 30, dry_run: bool = True) -> List[str]:
        """清理旧文件"""
        data_dir = Path(self.db_path).parent / 'images'
        removed = []
        
        if not data_dir.exists():
            return removed
        
        cutoff = time.time() - (days * 24 * 3600)
        
        for f in data_dir.rglob('*'):
            if f.is_file():
                if f.stat().st_mtime < cutoff:
                    if dry_run:
                        removed.append(str(f))
                    else:
                        f.unlink()
                        removed.append(str(f))
        
        return removed
